"""Tests for the loop in investigation.py, with a scripted model and the service's own tool code on the pack's data."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "service")]
import tc_service                                               # noqa: E402
from clients import RETRY_WAITS                                 # noqa: E402
from investigation import FINDING, LOOKUPS, Investigation       # noqa: E402

TOOLS = {t["name"]: t for t in tc_service.tool_list()}
with open(os.path.join(ROOT, "data", "breaks.json"), encoding="utf-8") as f:
    BREAKS = {b["confirmation_id"]: b for b in json.load(f)}


class Mcp:
    def __init__(self):
        self.service, self.calls = tc_service.Service(os.path.join(ROOT, "data")), []

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        return self.service.tool(name, arguments)


def say(*calls, text=""):
    return {"content": text, "tool_calls": [{"name": n, "arguments": a} for n, a in calls]}


def claim(cause, cid="TC-0305", evidence=()):
    return FINDING, {"confirmation_id": cid, "cause_code": cause, "evidence": list(evidence), "proposed_action": "x"}


HISTORY = ("get_trade_history", {"trade_ref": "LRC-T-5505"})


class Loop(unittest.TestCase):
    def go(self, *replies, cid="TC-0305", limit=12):
        """The last reply is repeated for ever, as a stuck model would."""
        self.mcp, self.seen, self.waits = Mcp(), [], []

        def model(confirmation_id, messages, tools):
            self.seen.append((json.loads(json.dumps(messages)), [t["name"] for t in tools]))
            r = replies[min(len(self.seen), len(replies)) - 1]
            return r(len(self.seen)) if callable(r) else r
        self.inv = Investigation(BREAKS[cid], self.mcp, TOOLS, limit, model=model, sleep=self.waits.append)
        finding = self.inv.run()
        self.assertLessEqual({n for n, _ in self.mcp.calls}, set(LOOKUPS))     # nothing else is ever called
        for messages, _ in self.seen:                                         # plain text only, for any chat model
            self.assertEqual([(m["role"], set(m)) for m in messages],
                             [("system", {"role", "content"}), ("user", {"role", "content"})])
        return finding["cause_code"], finding["evidence"]

    NOT_FOUND = ("CAUSE_NOT_FOUND", [])

    def test_right_cause_with_our_own_evidence(self):
        self.assertEqual(self.go(say(HISTORY), say(claim("TRADE_AMENDED", evidence=["LRC-T-0000"]))),
                         ("TRADE_AMENDED", ["LRC-T-5505"]))

    def test_refused_cause_then_right_one(self):
        self.assertEqual(self.go(say(claim("TRADE_SPLIT")), say(claim("TRADE_AMENDED"))), ("TRADE_AMENDED", ["LRC-T-5505"]))
        self.assertEqual(self.inv.rejected, ["TRADE_SPLIT"])

    def test_wrong_cause_repeated(self):
        self.assertEqual(self.go(say(claim("TRADE_AMENDED", "TC-0311")), cid="TC-0311"), self.NOT_FOUND)
        self.assertEqual(len(self.seen), 3)

    def test_look_up_after_our_check_made_it_is_still_run(self):
        self.go(say(claim("TRADE_SPLIT")), say(("get_trade", {"trade_ref": "LRC-T-5505"})), say(claim("CAUSE_NOT_FOUND")))
        self.assertEqual([n for n, _ in self.mcp.calls].count("get_trade"), 2)

    def test_limit(self):
        ask = lambda n: say(("get_trade", {"trade_ref": f"T-{n}"}))
        self.assertEqual(self.go(ask, limit=6), self.NOT_FOUND)
        self.assertEqual(len(self.mcp.calls), 6)
        self.assertEqual(self.seen[-1][1], [FINDING])

    def test_limit_within_one_reply_and_last_chance(self):
        many = say(*[("get_trade", {"trade_ref": f"T-{n}"}) for n in range(9)])
        self.assertEqual(self.go(many, say(claim("TRADE_AMENDED")), limit=6)[0], "TRADE_AMENDED")
        self.assertEqual(self.inv.lookups, 6)

    def test_repeats_end(self):
        self.assertEqual(self.go(say(HISTORY)), self.NOT_FOUND)
        self.assertEqual(len(self.mcp.calls), 1)

    def test_bad_calls_are_refused_and_counted(self):
        bad = [say(("delete_trade", {"trade_ref": "x"})), say(("get_trade_history", {})), say(("get_trade_history", '{"trade_ref": ')),
               say(("affirm_confirmation", {"confirmation_id": "TC-0305"})), say(("raise_break", {})), say(("ask_human", {})),
               say(("get_trade", {"trade_ref": "x", "zz": "y"})), say((None, None)), say(text="It was amended."),
               say(claim("TRADE_AMENDED", "TC-0306")), say((FINDING, "{")), say(claim(["TRADE_AMENDED"])), say(claim("MADE_UP"))]
        self.assertEqual(self.go(*bad, say(claim("CAUSE_NOT_FOUND"))), self.NOT_FOUND)
        self.assertEqual((self.inv.refused, self.mcp.calls), (len(bad), []))

    def test_odd_replies(self):
        for reply in ({"error": "timed out"}, {}, {"tool_calls": "x"}, {"tool_calls": [None, 5]}, {"content": None, "tool_calls": None}):
            self.assertEqual(self.go(reply), self.NOT_FOUND)

    def test_one_model_error_is_survived(self):
        self.assertEqual(self.go({"error": "timed out"}, say(claim("TRADE_AMENDED")))[0], "TRADE_AMENDED")

    def test_busy_model_is_retried_with_longer_waits(self):
        for code in (429, 503):
            busy = {"error": f"model call failed: HTTPError: HTTP Error {code}: busy"}
            self.assertEqual(self.go(busy, busy, busy, say(claim("TRADE_AMENDED")))[0], "TRADE_AMENDED")
            self.assertEqual(self.waits, [2, 4, 8])
            self.assertEqual(self.go(busy), self.NOT_FOUND)
            self.assertEqual((self.waits, len(self.seen)), (list(RETRY_WAITS), len(RETRY_WAITS) + 1))

    def test_waits_start_again_on_the_next_turn(self):
        busy = {"error": "HTTP Error 429: busy"}
        self.go(busy, say(HISTORY), busy, say(claim("TRADE_AMENDED")))
        self.assertEqual(self.waits, [2, 2])

    def test_errors_a_retry_cannot_fix(self):
        for code in (400, 401, 404):
            self.assertEqual(self.go({"error": f"HTTP Error {code}: no"}), self.NOT_FOUND)
            self.assertEqual((self.waits, len(self.seen)), ([], 1))

    def test_time_out_is_tried_once_more(self):
        self.assertEqual(self.go({"error": "TimeoutError: timed out"}), self.NOT_FOUND)
        self.assertEqual((self.waits, len(self.seen)), ([2], 2))

    def test_the_prompt_holds_every_step_in_order(self):
        both = say(HISTORY, ("get_trade", {"trade_ref": "LRC-T-5505"}))
        self.go(both, say(HISTORY), say(text="Let me think."), say(("get_trade", "{broken")), say(claim("TRADE_SPLIT")),
                say(claim("CAUSE_NOT_FOUND")))
        prompt = self.seen[-1][0][1]["content"]
        places = [prompt.index(x) for x in (
            "Step 1. You called get_trade_history", '"net_amount_before": "6300000.00"', "Step 2. You called get_trade with",
            "Step 3. You called get_trade_history", "already made this look-up", "Step 4. You answered with text", "Let me think.",
            "Step 5. You called get_trade", "refused: arguments must be an object", "Step 6. You called record_finding",
            "the records do not show TRADE_SPLIT", "Take the next step")]
        self.assertEqual(places, sorted(places))
        self.assertEqual(prompt.count('"net_amount_before": "6300000.00"'), 1)
        self.assertNotIn("What you have done so far", self.seen[0][0][1]["content"])

    def test_numbers_and_nulls_are_accepted(self):
        self.go(say(("search_trades", {"currency": "GBP", "min_amount": 6290000, "trade_date": None})), say(claim("CAUSE_NOT_FOUND")))
        self.assertEqual(self.mcp.calls, [("search_trades", {"currency": "GBP", "min_amount": "6290000"})])


if __name__ == "__main__":
    unittest.main()
