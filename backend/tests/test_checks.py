import copy
import json

from app.nightwatch.checks import apply_outcome, number_problems, outcome_from_text, quote_problems
from app.nightwatch.compiler import SEED_FILE, sanity
from tests.compile_corpus import CORPUS


def all_correct_pairs():
    pairs = list(CORPUS)
    pairs += list(json.loads(SEED_FILE.read_text(encoding="utf-8")).items())
    return pairs


def test_no_false_alarms_on_correct_translations():
    for text, rule in all_correct_pairs():
        r = copy.deepcopy(rule)
        assert apply_outcome(text, r) == [], text
        assert number_problems(text, r) is None, (text, number_problems(text, r))
        assert quote_problems(text, r) is None, text
        assert sanity(text, r) is None, text


def test_outcome_is_repaired_from_text():
    text, good = CORPUS[0]  # DECLINE, ACCOUNT_TAKEOVER, freeze, stop
    bad = copy.deepcopy(good)
    bad["then"] = {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False}
    bad["stop"] = False
    apply_outcome(text, bad)
    assert bad["then"] == good["then"] and bad["stop"] is True
    assert outcome_from_text("Hold it for the analysts with no fraud reason and keep checking the rest.") == \
        {"decision": "HOLD", "reason": "NONE", "freeze": False, "stop": False}
    # words inside quoted memo values are data, not outcome words
    o = outcome_from_text('Approve it with no fraud reason when the memo contains any of these, ignoring case: '
                          '"decline", "card testing". Don\'t check any further rules.')
    assert o == {"decision": "APPROVE", "reason": "NONE", "freeze": False, "stop": True}


def test_number_and_quote_checks_catch_mistakes():
    text, good = CORPUS[0]
    bad = copy.deepcopy(good)
    bad["when"]["all"][2]["any"][0]["value"] = 5000  # said 50000
    assert "50000" in number_problems(text, bad)
    text, good = CORPUS[2]  # memo contains "gift", "prize", "লটারি"
    bad = copy.deepcopy(good)
    bad["when"]["all"][2]["value"] = ["Gift", "prize", "লটারি"]
    assert "gift" in quote_problems(text, bad)
