"""Per-night state plus the sequencer: puts events back in seq order, waits gap_timeout_ms for a
missing seq, then gives it up. Duplicates get the stored answer. Each night is independent."""
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("nightwatch")

Result = tuple[int, dict]


def payload_key(ev: dict) -> str:
    """Identity of an event for duplicate detection. received_at is network metadata, not payload."""
    return json.dumps({k: v for k, v in ev.items() if k != "received_at"}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False)


@dataclass
class Pending:
    key: str
    event: dict
    arrived: float
    future: asyncio.Future
    compile_task: asyncio.Task | None = None


@dataclass
class Session:
    sid: str
    config: dict
    accounts: dict[str, int]                      # account_id -> available balance
    owners: dict[str, str]                        # account_id -> customer_id (config.accounts)
    gap_ms: int
    hold_capacity: int
    rules: list[dict] = field(default_factory=list)   # compiled live ruleset
    default: dict = field(default_factory=lambda: {"decision": "APPROVE", "reason": "NONE"})
    holds: dict[int, dict] = field(default_factory=dict)   # seq -> open hold
    frozen: set[str] = field(default_factory=set)
    fraud_payees: set[str] = field(default_factory=set)
    holds_used: dict[tuple, int] = field(default_factory=dict)  # (date, hour) in Dhaka -> final HOLDs
    history: list[tuple[dict, float]] = field(default_factory=list)  # processed events, seq order
    by_seq: dict[int, dict] = field(default_factory=dict)            # processed seq -> event
    decisions: dict[int, str] = field(default_factory=dict)          # processed seq -> decision
    done: dict[int, tuple[str, Result]] = field(default_factory=dict)  # seq -> (payload key, answer)
    pending: dict[int, Pending] = field(default_factory=dict)
    given_up: set[int] = field(default_factory=set)
    next_seq: int = 1
    rules_queue: list = field(default_factory=list)  # [(compile task, default)] not yet live, seq order
    pumping: bool = False
    gap_task: asyncio.Task | None = None

    @classmethod
    def from_start(cls, ev: dict) -> "Session":
        cfg = ev["config"]
        return cls(
            sid=ev["session_id"], config=cfg,
            accounts={a["account_id"]: a["balance"] for a in cfg["accounts"]},
            owners={a["account_id"]: a["customer_id"] for a in cfg["accounts"]},
            gap_ms=cfg["gap_timeout_ms"], hold_capacity=cfg["hold_capacity_per_hour"],
            default=dict(cfg["rules"].get("default") or {"decision": "APPROVE", "reason": "NONE"}),
        )


STALE: Result = (409, {"error": "STALE_SEQ"})
MISMATCH: Result = (409, {"error": "PAYLOAD_MISMATCH"})


class Sequencer:
    """Owns all sessions. process(session, pending) -> Result is the decision pipeline."""

    def __init__(self, process, start_compile):
        self.sessions: dict[str, Session] = {}
        self._process = process
        self._start_compile = start_compile

    async def submit(self, ev: dict) -> Result:
        sid, seq = ev["session_id"], ev["seq"]
        s = self.sessions.get(sid)
        if s is None:  # validation guarantees this is a SESSION_START
            s = self.sessions[sid] = Session.from_start(ev)
        key = payload_key(ev)

        if seq in s.done:
            stored_key, result = s.done[seq]
            return result if stored_key == key else MISMATCH
        if seq in s.pending:
            p = s.pending[seq]
            return await asyncio.shield(p.future) if p.key == key else MISMATCH
        if seq < s.next_seq or seq in s.given_up:
            return STALE

        loop = asyncio.get_running_loop()
        p = Pending(key, ev, time.monotonic(), loop.create_future())
        if ev["type"] in ("RULES_UPDATE", "SESSION_START"):
            # compile speculatively while the event waits for its turn
            rs = ev["rules"] if ev["type"] == "RULES_UPDATE" else ev["config"]["rules"]
            p.compile_task = self._start_compile(rs)
        s.pending[seq] = p
        await self._pump(s)
        return await asyncio.shield(p.future)

    async def _pump(self, s: Session) -> None:
        if s.pumping:
            return  # the running pump will pick the new event up
        s.pumping = True
        try:
            while s.next_seq in s.pending:
                seq = s.next_seq
                p = s.pending[seq]
                try:
                    result = await self._process(s, p)
                except Exception:  # never wedge a night on one bad event
                    log.exception("processing failed sid=%s seq=%s", s.sid, seq)
                    result = (500, {"error": "INTERNAL"})
                s.done[seq] = (p.key, result)
                del s.pending[seq]
                s.next_seq = seq + 1
                if not p.future.done():
                    p.future.set_result(result)
        finally:
            s.pumping = False
        self._arm_gap_timer(s)

    def _arm_gap_timer(self, s: Session) -> None:
        if s.pumping or not s.pending or s.next_seq in s.pending:
            return
        if s.gap_task is not None and not s.gap_task.done():
            return
        blocked = s.next_seq
        later = [p.arrived for q, p in s.pending.items() if q > blocked]
        if not later:
            return
        # The missing seq became visible when the first later event arrived
        delay = min(later) + s.gap_ms / 1000 - time.monotonic()
        s.gap_task = asyncio.create_task(self._gap_expired(s, blocked, max(0.0, delay)))

    async def _gap_expired(self, s: Session, blocked: int, delay: float) -> None:
        await asyncio.sleep(delay)
        s.gap_task = None
        if not s.pumping and s.next_seq == blocked and blocked not in s.pending:
            log.info("gave up sid=%s seq=%s", s.sid, blocked)
            s.given_up.add(blocked)
            s.next_seq = blocked + 1
            await self._pump(s)
        else:
            self._arm_gap_timer(s)
