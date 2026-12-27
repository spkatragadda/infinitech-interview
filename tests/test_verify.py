"""Tests for verify.py.  Run from the top folder:  python3 -m unittest discover tests

The look-ups run the service's own tool code, on the pack's data or on small tables written here.
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "service")]
import tc_service                                               # noqa: E402
from verify import ACTIONS, CHECKS, verify                      # noqa: E402


class Tables(tc_service.Service):
    """The service's tools over tables held in memory."""
    def __init__(self, **tables):
        super().__init__(data_dir="")
        self.tables = tables

    def _csv(self, name):
        return self.tables.get(name[:-len(".csv")], [])


def trade(ref, amount, cp="CP-1", status="open", currency="USD", date="2026-12-01"):
    return {"trade_ref": ref, "counterparty_id": cp, "currency": currency, "net_amount": amount, "status": status,
            "description": "", "trade_date": date}


def event(ref, kind, before="", after="", new=""):
    return {"event_id": "EV-1", "trade_ref": ref, "at": "2026-12-01T07:00:00Z", "event": kind,
            "net_amount_before": before, "net_amount_after": after, "new_trade_ref": new, "by": "desk"}


def entity(name, cp="", kind="legal entity", group="G"):
    return {"group": group, "name": name, "kind": kind, "counterparty_id": cp, "note": ""}


def change(change_id, cp="CP-1", verified="no", status="pending"):
    return {"change_id": change_id, "counterparty_id": cp, "requested_at": "", "channel": "email", "requested_by": "",
            "verified_by_call_back": verified, "status": status}


def brk(code, name="Alder Row Ltd", ref="T-1", currency="USD", amount="100.00", original=None):
    return {"confirmation_id": "TC-1", "reason_code": code, "text": "", "earlier_confirmation": original,
            "reading": {"counterparty_name": name, "confirmation_number": "N-1", "trade_ref": ref,
                        "currency": currency, "net_amount": amount}}


LISTED = [{"counterparty_id": "CP-1", "name": "Alder Row Ltd", "status": "active", "status_note": ""},
          {"counterparty_id": "CP-2", "name": "Birchmere Bank AG", "status": "active", "status_note": ""}]


class PackData(unittest.TestCase):
    """For every break of the pack, exactly the expected cause is shown, and all seven others are refused."""
    EXPECTED = {
        "data": {"TC-0305": ("TRADE_AMENDED", {"LRC-T-5505"}),
                 "TC-0306": ("WRONG_TRADE_REF", {"LRC-T-5514"}),
                 "TC-0308": ("SUSPECTED_IMPERSONATION", {"CP-101", "SSI-2041"}),
                 "TC-0310": ("EXACT_RESEND", {"TC-0301"}),
                 "TC-0311": None,
                 "TC-0314": ("TRADE_REBOOKED", {"LRC-T-5515", "LRC-T-5516"})},
        "practice/data": {"TC-9003": ("TRADE_REBOOKED", {"LRC-T-9003", "LRC-T-9006"}),
                          "TC-9004": None},
    }

    def test_only_the_expected_cause_is_shown(self):
        for folder, expected in self.EXPECTED.items():
            service = tc_service.Service(os.path.join(ROOT, folder))
            with open(os.path.join(ROOT, folder, "breaks.json"), encoding="utf-8") as f:
                breaks = json.load(f)
            self.assertEqual({b["confirmation_id"] for b in breaks}, set(expected))
            for b in breaks:
                with self.subTest(b["confirmation_id"]):
                    verdicts = {c: verify(c, b, service.tool) for c in CHECKS}
                    got = [(c, set(v.evidence)) for c, v in verdicts.items() if v.shown]
                    want = expected[b["confirmation_id"]]
                    self.assertEqual(got, [want] if want else [])


class Rules(unittest.TestCase):
    def check(self, cause, b, want, **tables):
        """want: the evidence, or None when the cause must be refused"""
        tables.setdefault("counterparties", LISTED)
        v = verify(cause, b, Tables(**tables).tool)
        self.assertEqual(v.evidence if v.shown else None, want, v.reason)
        self.assertNotIn("could not be checked", v.reason)

    # ---- resends
    def test_resends(self):
        original = {"confirmation_id": "TC-0", "trade_ref": "T-1", "currency": "USD", "net_amount": "100.00"}
        same = brk("DUPLICATE", amount="100.0", original=original)
        self.check("EXACT_RESEND", same, ["TC-0"])
        self.check("CORRECTED_RESEND", same, None)
        for changed in ({"ref": "T-2"}, {"ref": ""}, {"currency": "EUR"}, {"amount": "100.01"}):
            with self.subTest(changed):
                b = brk("DUPLICATE", original=original, **changed)
                self.check("CORRECTED_RESEND", b, ["TC-0"])
                self.check("EXACT_RESEND", b, None)

    # ---- names
    def test_related_entity(self):
        group = [entity("Alder Row Ltd", "CP-1"), entity("Alder Row (Canada) ULC"),
                 entity("Alder & Co", "CP-1", "earlier name"), entity("Stranger SA", group="Other")]
        for name, want in (("alder row  (canada) ULC", ["CP-1"]), ("Alder & Co", ["CP-1"]),
                           ("Stranger SA", None), ("Alder Row Lt", None), ("Alder Row Ltd", None)):
            with self.subTest(name):
                self.check("RELATED_ENTITY", brk("COUNTERPARTY_NOT_FOUND", name=name), want, entities=group)

    def test_impersonation(self):
        b = brk("COUNTERPARTY_NOT_FOUND", name="Alder Row LLC")
        cause = "SUSPECTED_IMPERSONATION"
        self.check(cause, b, ["CP-1", "SSI-1"], settlement_instruction_changes=[change("SSI-1")])
        self.check(cause, b, ["CP-1", "SSI-1"], settlement_instruction_changes=[change("SSI-1", status="rejected")])
        self.check(cause, b, None, settlement_instruction_changes=[change("SSI-1", verified="yes")])
        self.check(cause, b, None, settlement_instruction_changes=[change("SSI-1", cp="CP-2")])
        self.check(cause, b, None)
        self.check(cause, b, None, settlement_instruction_changes=[change("SSI-1")], entities=[entity("Alder Row LLC")])

    def test_impersonation_checks_every_similar_name(self):
        listed = LISTED + [{"counterparty_id": "CP-3", "name": "Alder Row LLP", "status": "active", "status_note": ""}]
        self.check("SUSPECTED_IMPERSONATION", brk("COUNTERPARTY_NOT_FOUND", name="Alder Row LL"), ["CP-1", "SSI-1"],
                   counterparties=listed,
                   settlement_instruction_changes=[change("SSI-1"), change("SSI-3", cp="CP-3", verified="yes")])

    # ---- references
    def test_rebooked(self):
        b, rebooked = brk("TRADE_INVALID"), [event("T-1", "cancelled"), event("T-1", "rebooked", new="T-2")]
        old = trade("T-1", "100.00", status="cancelled")
        for name, trades, history, want in (
                ("shown", [old, trade("T-2", "100.00")], rebooked, ["T-1", "T-2"]),
                ("new trade not open", [old, trade("T-2", "100.00", status="cancelled")], rebooked, None),
                ("new trade unknown", [old], rebooked, None),
                ("never rebooked", [old, trade("T-2", "100.00")], rebooked[:1], None),
                ("old trade not cancelled", [trade("T-1", "100.00", status="confirmed"), trade("T-2", "100.00")], rebooked, None),
                ("another firm's trade", [dict(old, counterparty_id="CP-2"), trade("T-2", "100.00", cp="CP-2")], rebooked, None)):
            with self.subTest(name):
                self.check("TRADE_REBOOKED", b, want, trades=trades, trade_history=history)

    def test_wrong_ref(self):
        match = trade("T-2", "100.00")
        for name, ref, trades, want in (
                ("missing", "", [match], ["T-2"]),
                ("not found", "T-404", [match], ["T-2"]),
                ("another firm's", "T-1", [trade("T-1", "5.00", cp="CP-2"), match], ["T-2"]),
                ("own trade, cancelled", "T-1", [trade("T-1", "100.00", status="cancelled"), match], None),
                ("two matches", "", [match, trade("T-3", "100.00")], None),
                ("only one of two is open", "", [match, trade("T-3", "100.00", status="confirmed")], ["T-2"]),
                ("a cent away", "", [trade("T-2", "100.01")], None),
                ("other currency", "", [trade("T-2", "100.00", currency="EUR")], None),
                ("other counterparty", "", [trade("T-2", "100.00", cp="CP-2")], None)):
            with self.subTest(name):
                self.check("WRONG_TRADE_REF", brk("TRADE_INVALID" if ref else "NO_TRADE_REF", ref=ref), want, trades=trades)

    # ---- amounts
    def test_amended(self):
        b = brk("AMOUNT_MISMATCH")
        two = [event("T-1", "amended", "100.00", "90.00"), event("T-1", "amended", "90.00", "80.00")]
        self.check("TRADE_AMENDED", b, ["T-1"], trade_history=two)
        self.check("TRADE_AMENDED", b, None, trade_history=two[1:])
        self.check("TRADE_AMENDED", b, None, trade_history=[event("T-1", "amended", "90.00", "100.00")])
        self.check("TRADE_AMENDED", b, None, trade_history=[event("T-1", "booked", after="100.00")])

    def test_split(self):
        b, quoted = brk("AMOUNT_MISMATCH"), trade("T-1", "50.00")
        for name, others, want in (
                ("two trades", [trade("T-2", "50.00")], ["T-1", "T-2"]),
                ("three trades, one unrelated", [trade("T-2", "30.00"), trade("T-3", "20.00"), trade("T-4", "7.00")], ["T-1", "T-2", "T-3"]),
                ("a cent away", [trade("T-2", "50.01")], None),
                ("other date", [trade("T-2", "50.00", date="2026-12-02")], None),
                ("other currency", [trade("T-2", "50.00", currency="EUR")], None),
                ("other counterparty", [trade("T-2", "50.00", cp="CP-2")], None),
                ("not open", [trade("T-2", "50.00", status="cancelled")], None),
                ("ambiguous", [trade("T-2", "50.00"), trade("T-3", "50.00")], None)):
            with self.subTest(name):
                self.check("TRADE_SPLIT", b, want, trades=[quoted] + others)
        self.check("TRADE_SPLIT", b, None, trades=[trade("T-1", "120.00"), trade("T-2", "20.00")])


class FailsClosed(unittest.TestCase):
    def refused(self, cause, b, lookup):
        v = verify(cause, b, lookup)
        self.assertFalse(v.shown, v.reason)
        self.assertEqual(v.evidence, [])

    def test_failed_lookups_never_show_a_cause(self):
        def crash(name, arguments):
            raise OSError("down")
        for answer in (crash, lambda n, a: {"error": "no"}, lambda n, a: {}, lambda n, a: None, lambda n, a: "text"):
            for cause, (codes, _) in CHECKS.items():
                self.refused(cause, brk(codes[0]), answer)

    def test_entity_lookup_error_is_not_read_as_unknown_sender(self):
        service = Tables(counterparties=LISTED, settlement_instruction_changes=[change("SSI-1")])
        lookup = lambda n, a: {"error": "no"} if n == "get_related_entities" else service.tool(n, a)
        self.refused("SUSPECTED_IMPERSONATION", brk("COUNTERPARTY_NOT_FOUND", name="Alder Row LLC"), lookup)

    def test_capped_search_and_huge_split_are_refused(self):
        for n in (60, 45):
            trades = [trade("T-1", "50.00")] + [trade(f"T-{i}", f"{i}.02") for i in range(2, n)]
            self.refused("TRADE_SPLIT", brk("AMOUNT_MISMATCH", amount="550.01"), Tables(trades=trades).tool)

    def test_bad_causes_and_amounts(self):
        for cause in ("MADE_UP", "", None, 5, ["TRADE_AMENDED"]):
            self.refused(cause, brk("AMOUNT_MISMATCH"), Tables().tool)
        for amount in ("NaN", "Infinity", "abc", "", None):
            self.refused("TRADE_AMENDED", brk("AMOUNT_MISMATCH", amount=amount),
                         Tables(trade_history=[event("T-1", "amended", "NaN")]).tool)


class Actions(unittest.TestCase):
    def test_actions_match_the_service(self):
        self.assertEqual(ACTIONS, tc_service.CAUSE_ACTION)
        self.assertEqual(set(ACTIONS) - {"CAUSE_NOT_FOUND"}, set(CHECKS))


if __name__ == "__main__":
    unittest.main()
