"""Tests for policy.py, the process command and the server's two rules, without a service or a model."""
import contextlib
import io
import os
import sys
import unittest
from decimal import Decimal
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import agent                                                    # noqa: E402
import policy                                                   # noqa: E402
import server                                                   # noqa: E402


def text(number="N-1", ref="T-1", amount="1,000.00", currency="USD", name="Acme Ltd"):
    return f"{name}\nOur ref: {number}\nYour ref: {ref}\nNet amount: {currency} {amount}\n"


def reads(number="N-1", ref="T-1", amount="1000.00", currency="USD", name="Acme Ltd"):
    return {"tool_calls": [{"name": "submit_reading", "arguments": {"counterparty_name": name, "confirmation_number": number, "trade_ref": ref,
                                                                    "currency": currency, "net_amount": amount}}]}


class Mcp:
    def __init__(self, approved=True, trade=None, status="active", broken=()):
        self.calls, self.approved, self.status, self.broken = [], approved, status, broken
        self.trade = dict({"trade_ref": "T-1", "counterparty_id": "CP-1", "currency": "USD", "net_amount": "1000.00", "status": "open"}, **trade or {})

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        if name in self.broken:
            return {"error": "down"}
        if name == "lookup_counterparty":
            return {"found": True, "counterparty": {"counterparty_id": "CP-1", "status": self.status}} if arguments["name"] == "Acme Ltd" else {"found": False}
        if name == "get_trade":
            return {"found": True, "trade": self.trade} if arguments["trade_ref"] == self.trade["trade_ref"] else {"found": False}
        return {"approved": self.approved} if name == "ask_human" else {"ok": True}


class Process(unittest.TestCase):
    def go(self, items, mcp=None):
        """items: [(text, the model's replies)] -> [the outcome of each]"""
        self.mcp, self.breaks, earlier, out = mcp or Mcp(), [], [], []
        session = agent.Session.__new__(agent.Session)
        session.mcp, session.verbose, session.all_recorded = self.mcp, False, True
        for i, (message, replies) in enumerate(items):
            replies = iter(replies)
            with mock.patch.object(agent, "call_model", lambda *a, **k: next(replies)), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.breaks.append(agent.process_one({"confirmation_id": f"TC-{i}", "received_at": "", "text": message}, earlier, session))
            last = [c for c in self.mcp.calls if c[0] in ("affirm_confirmation", "raise_break")]
            self.assertEqual(len(last), i + 1)
            out.append(last[-1][1].get("reason_code", "AFFIRMED"))
        return out

    def one(self, mcp=None, **fields):
        shown = dict(fields, **({"amount": f"{Decimal(fields['amount']):,.2f}"} if "amount" in fields else {}))
        return self.go([(text(**shown), [reads(**fields)])], mcp)[0]

    def test_reason_codes_and_their_order(self):
        self.assertEqual(self.one(), "AFFIRMED")
        self.assertEqual(self.one(currency="CHF", name="Nobody Ltd"), "CURRENCY_NOT_SUPPORTED")
        self.assertEqual(self.one(name="Nobody Ltd"), "COUNTERPARTY_NOT_FOUND")
        self.assertEqual(self.one(Mcp(status="inactive"), ref=""), "COUNTERPARTY_INACTIVE")
        self.assertEqual(self.one(Mcp(status="suspended")), "COUNTERPARTY_SUSPENDED")
        self.assertEqual(self.one(ref=""), "NO_TRADE_REF")
        for trade in ({"trade_ref": "T-2"}, {"counterparty_id": "CP-2"}, {"status": "confirmed"}, {"currency": "EUR"}):
            self.assertEqual(self.one(Mcp(trade=trade), amount="9.00"), "TRADE_INVALID")

    def test_tolerance_is_a_share_of_our_amount(self):
        for amount, want in (("1001.00", "AFFIRMED"), ("999.00", "AFFIRMED"), ("1001.01", "AMOUNT_MISMATCH"), ("998.99", "AMOUNT_MISMATCH")):
            self.assertEqual(self.one(amount=amount), want)

    def test_limit(self):
        at = lambda usd, approved=True: self.one(Mcp(approved, {"net_amount": usd}), amount=usd)
        asked = lambda: sum(1 for c in self.mcp.calls if c[0] == "ask_human")
        self.assertEqual((at("10000000.00", False), asked()), ("AFFIRMED", 0))
        self.assertEqual((at("10000000.01", True), asked()), ("AFFIRMED", 1))
        for answer in (False, None, "yes", 1):
            self.assertEqual((at("10000000.01", answer), asked()), ("HUMAN_DECLINED", 1))
        self.assertEqual(policy.to_usd(Decimal("0.125"), "USD"), Decimal("0.13"))

    def test_duplicates(self):
        again = (text(), [reads()])
        self.assertEqual(self.go([again, again, (text("N-2"), [reads("N-2")])]), ["AFFIRMED", "DUPLICATE", "AFFIRMED"])
        self.assertEqual(self.breaks[1]["earlier_confirmation"]["confirmation_id"], "TC-0")
        self.assertEqual(self.go([(text(currency="CHF"), [reads(currency="CHF")]), again]), ["CURRENCY_NOT_SUPPORTED", "DUPLICATE"])

    def test_duplicate_of_a_message_that_could_not_be_read(self):
        self.assertEqual(self.go([(text(), [{"error": "HTTP Error 400"}]), (text(), [reads()])]), ["CANNOT_READ", "DUPLICATE"])

    def test_a_refused_reading_gets_one_more_try(self):
        self.assertEqual(self.go([(text(), [reads(amount="9.00"), reads()])]), ["AFFIRMED"])
        self.assertEqual(self.go([(text(), [reads(amount="9.00"), reads(amount="8.00")])]), ["CANNOT_READ"])
        self.assertEqual(self.go([(text(), [{"content": "hello"}, {"tool_calls": [{"name": "affirm_confirmation", "arguments": {}}]}])]), ["CANNOT_READ"])

    def test_failed_look_ups_never_affirm(self):
        for tool in ("lookup_counterparty", "get_trade"):
            self.assertEqual(self.one(Mcp(broken=(tool,))), "CANNOT_READ")
        self.assertEqual(self.one(Mcp(trade={"net_amount": "20000000.00"}, broken=("ask_human",)), amount="20000000.00"), "HUMAN_DECLINED")


class ServerRules(unittest.TestCase):
    def setUp(self):
        server._approved.clear(), server._decided.clear()

    def affirm(self, usd, limit="100.00", cid="TC-1"):
        return server.rule_problem("affirm_confirmation", {"confirmation_id": cid, "note": "", "net_amount_usd": usd, "approval_limit_usd": limit})

    def test_amounts_and_yes(self):
        self.assertIsNone(self.affirm("100.00"))
        for bad in ("NaN", "Infinity", "-1", "1e9", "1,000", "1_0", "", "٣"):
            self.assertIsNotNone(self.affirm(bad))
            self.assertIsNotNone(self.affirm("1.00", bad))
        self.assertIsNotNone(self.affirm("100.01"))
        server.remember("ask_human", {"confirmation_id": "TC-1"}, {"approved": True})
        self.assertIsNone(self.affirm("100.01"))
        self.assertIsNotNone(self.affirm("100.01", cid="TC-2"))
        server.remember("ask_human", {"confirmation_id": "TC-1"}, {"approved": False})
        self.assertIsNotNone(self.affirm("100.01"))

    def test_one_outcome(self):
        server.remember("raise_break", {"confirmation_id": "TC-1"}, {"ok": False})
        self.assertIsNone(self.affirm("1.00"))
        server.remember("raise_break", {"confirmation_id": "TC-1"}, {"ok": True})
        self.assertIsNotNone(self.affirm("1.00"))


if __name__ == "__main__":
    unittest.main()
