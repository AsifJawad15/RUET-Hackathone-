import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("LOG_LEVEL", "WARNING")

from app.main import app, sequencer  # noqa: E402
from app.nightwatch import compiler  # noqa: E402

# Night 0 file: NIGHT0_PATH env var, else tests/data/, else the sibling problem_set folder of the local setup
_CANDIDATES = [os.getenv("NIGHT0_PATH") or "",
               Path(__file__).parent / "data" / "Night_Watch_Night_0.json",
               Path(__file__).resolve().parents[3] / "BYTECITY_AIHackathon_RUET_CSEFEST_2K27" / "problem_set"
               / "Night_Watch_Night_0.json"]
NIGHT0 = next((Path(c) for c in _CANDIDATES if c and Path(c).is_file()), None)


@pytest.fixture
async def client():
    compiler.load_seed()
    sequencer.sessions.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.fixture
def post(client):
    async def _post(ev):
        r = await client.post("/decide", json=ev)
        return r.status_code, r.json()
    return _post
