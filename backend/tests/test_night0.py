import copy

import pytest

from tests.conftest import NIGHT0
from tests.replay import load, replay

pytestmark = pytest.mark.skipif(NIGHT0 is None, reason="Night 0 file not found: set NIGHT0_PATH")


async def test_night0_matches_expected(post):
    problems = await replay(load(NIGHT0), post)
    assert problems == []


async def test_night0_twice_in_parallel_sessions_are_isolated(post):
    import asyncio

    a = load(NIGHT0)
    b = copy.deepcopy(a)
    for d in b["deliveries"]:
        d["event"]["session_id"] = "S-OTHER"
    pa, pb = await asyncio.gather(replay(a, post), replay(b, post))
    assert pa == [] and pb == []


async def test_night0_duplicates_get_identical_answers(post):
    night = load(NIGHT0)
    first = []
    for d in night["deliveries"]:
        first.append(await post(d["event"]))
    again = [await post(d["event"]) for d in night["deliveries"]]
    assert again == first
