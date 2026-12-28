"""Tests for the check in reading.py, mostly on layouts and number formats that are not in the pack."""
import os
import sys
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from reading import FIELDS, NUMBER, clean_reading, parse_number, plain, problem_with      # noqa: E402

A = ("Acme Securities Ltd", "AC-771", "LRC-T-7001")


def r(name, number, ref, currency, amount):
    return dict(zip(FIELDS, (name, number, ref, currency, amount)))


LAYOUTS = {
    "french": ("De : ops@banque.example\nBanque Delorme SA\nAvis d'opéré\n\nNotre référence : BD/2026/118\nVotre référence : LRC-T-7002\n"
               "Montant principal : 9 513 600,00 EUR\nIntérêts courus : 86 400,00 EUR\nMontant net : 9 600 000,00 EUR\n",
               r("Banque Delorme SA", "BD/2026/118", "LRC-T-7002", "EUR", "9600000.00")),
    "swiss": ("Zürcher Handelsbank AG\nUnsere Referenz: ZH-55\nIhre Referenz: LRC-T-7003\nKurswert: CHF 1’200’000.00\nMarchzinsen: CHF 10’500.50\n"
              "Nettobetrag: CHF 1’210’500.50\n", r("Zürcher Handelsbank AG", "ZH-55", "LRC-T-7003", "CHF", "1210500.50")),
    "spanish": ("Banco Ribera SA\nNuestra referencia: BR-9\nSu referencia: LRC-T-7004\nPrincipal: EUR 1.982.000,00\nIntereses: EUR 18.000,00\n"
                "Importe neto: EUR 2.000.000,00\n", r("Banco Ribera SA", "BR-9", "LRC-T-7004", "EUR", "2000000.00")),
    "symbols, no space": ("Trade confirmation from Acme Securities Ltd\nOur ref AC-771 / Your ref LRC-T-7001\nPrincipal £4,707,250.00\nAccrued £42,750.00\nTotal due £4,750,000.00\n",
                          r(*A, "GBP", "4750000.00")),
    "currency stated once": ("ACME SECURITIES LTD\nCONFIRMATION NO: AC-771\nCLIENT TRADE ID: LRC-T-7001\nCURRENCY: USD\nPRINCIPAL: 990,000.00\nACCRUED: 10,000.00\nNET: 1,000,000.00\n",
                             r("Acme Securities Ltd", "AC-771", "LRC-T-7001", "USD", "1000000.00")),
    "no decimals": ("Acme Securities Ltd\nOur reference: AC-771\nYour reference: LRC-T-7001\nWe sold you 1,000,000 nominal Foo 4% 2031.\nSettlement amount: USD 1,000,000\n", r(*A, "USD", "1000000.00")),
    "no separators": ("Acme Securities Ltd\nOur reference: AC-771\nYour reference: LRC-T-7001\nNet amount USD 1000250.75\n", r(*A, "USD", "1000250.75")),
    "millions": ("Acme Securities Ltd\nOur reference: AC-771\nYour reference: LRC-T-7001\nNet consideration: USD 9.6 million\n", r(*A, "USD", "9600000.00")),
    "lakhs": ("Acme Securities Ltd\nOur reference: AC-771\nYour reference: LRC-T-7001\nNet amount: USD 96,00,000.00\n", r(*A, "USD", "9600000.00")),
    "table": ("Acme Securities Ltd\nOur reference | Your reference\nAC-771 | LRC-T-7001\nPrincipal | Accrued | Net\nUSD 990,000.00 | USD 10,000.00 | USD 1,000,000.00\n", r(*A, "USD", "1000000.00")),
    "label above value": ("Acme Securities Ltd\n\nOUR REFERENCE\nAC-771\nYOUR REFERENCE\nLRC-T-7001\nPRINCIPAL\nUSD 990,000.00\nINTEREST\nUSD 10,000.00\nNET AMOUNT\nUSD 1,000,000.00\n",
                          r(*A, "USD", "1000000.00")),
    "unknown language, sums up": ("Acme Securities Ltd\nRef: AC-771\nYour ref: LRC-T-7001\nHoofdsom: EUR 990.000,00\nRente: EUR 10.000,00\nTe betalen: EUR 1.000.000,00\n", r(*A, "EUR", "1000000.00")),
    "prose, wrapped": ("Dear team,\n\nAcme Securities Ltd hereby confirms that we sold to you 1,050,000 nominal Foo 4.25% 2031 on 2 December 2026\nunder your reference LRC-T-7001 (ours: AC-771). The net\n"
                       "consideration is USD 1,000,000.00, being principal of USD 990,000.00\nand accrued interest of USD 10,000.00.\n", r(*A, "USD", "1000000.00")),
    "sender at the end": ("Dear Sirs,\nwe confirm the purchase of Sable Creek Utilities plc 3.80% 2030, your trade LRC-T-7001, our number AC-771.\nNet amount: US$1,000,000.00\n\nRegards\nAcme Securities Ltd\n",
                          r(*A, "USD", "1000000.00")),
    "both parties named": ("Seller: Acme Securities Ltd\nBuyer: Larkspur Ridge Capital LLP\nOur ref.: AC-771\nYour ref.: LRC-T-7001\nNet amount (principal plus accrued interest): USD 1,000,000.00\n", r(*A, "USD", "1000000.00")),
    "fee": ("Acme Securities Ltd\nOur ref: AC-771\nYour ref: LRC-T-7001\nGross amount: USD 1,000,500.00\nFees: USD 500.00\nNet amount: USD 1,000,000.00\n", r(*A, "USD", "1000000.00")),
    "amount only": ("Acme Securities Ltd\nOur ref: AC-771\nYour ref: LRC-T-7001\nAmount: 1,000,000.00 USD\n", r(*A, "USD", "1000000.00")),
    "dollar value as well": ("Acme Securities Ltd\nOur ref: AC-771\nYour ref: LRC-T-7001\nNet amount: EUR 1,000,000.00 (USD 1,080,000.00)\n", r(*A, "EUR", "1000000.00")),
    "no reference": ("Acme Securities Ltd\nOur ref: AC-771\nYour ref:\nNet amount: USD 1,000,000.00\nNot to be confused with LRC-T-7009.\n", r("Acme Securities Ltd", "AC-771", "", "USD", "1000000.00")),
    "another trade mentioned": ("Acme Securities Ltd\nOur ref: AC-771\nYour ref: LRC-T-7001\nNet amount: USD 1,000,000.00\nThis is separate from LRC-T-7009.\n", r(*A, "USD", "1000000.00")),
}


class Layouts(unittest.TestCase):
    def test_right_readings_are_trusted(self):
        for name, (text, reading) in LAYOUTS.items():
            with self.subTest(name):
                self.assertIsNone(problem_with(reading, text))

    def test_every_other_number_of_the_message_is_refused(self):
        for name, (text, reading) in LAYOUTS.items():
            for m in NUMBER.finditer(plain(text)):
                value = parse_number(m.group())
                if value and value != Decimal(reading["net_amount"]):
                    with self.subTest(name, value=value):
                        self.assertIsNotNone(problem_with(dict(reading, net_amount=str(value)), text))

    def test_changed_readings_are_refused(self):
        for name, (text, reading) in LAYOUTS.items():
            amount = Decimal(reading["net_amount"])
            changes = [{"net_amount": str(v)} for v in (amount * 10, amount / 10, amount + 1, amount - Decimal("0.01"))]
            changes += [{"currency": "JPY"}, {"counterparty_name": "Acme Securities LLC"}, {"counterparty_name": "Larkspur"},
                        {"confirmation_number": reading["confirmation_number"][:-1]}, {"confirmation_number": reading["confirmation_number"] + "1"},
                        {"trade_ref": "LRC-T-7009"}, {"trade_ref": "LRC-T-700"}]
            changes += [{"trade_ref": ""}, {"confirmation_number": reading["trade_ref"]}] if reading["trade_ref"] and name != "table" else []
            for change in changes:
                with self.subTest(name, **change):
                    self.assertIsNotNone(problem_with(dict(reading, **change), text))


class Traps(unittest.TestCase):
    BASE = "Our ref: AC-771\nYour ref: LRC-T-7001\nNet amount: USD 1,000,000.00\n"

    def refused(self, text, name="Acme Securities Ltd", **change):
        self.assertIsNotNone(problem_with(dict(r(*A, "USD", "1000000.00"), counterparty_name=name, **change), text))

    def test_another_sender(self):
        self.refused("Acme Securities (Canada) ULC\nformerly Acme Securities Ltd\n" + self.BASE)
        self.refused("Bolder Trading LLC\n" + self.BASE + "We act for Acme Securities Ltd in this trade.\n")
        self.refused("Acme Securities Ltd (Canada)\n" + self.BASE)
        self.refused("Acme Securities Ltd\n" + self.BASE, name="Acme Securities")
        self.refused("To Larkspur Ridge Capital\nAcme Securities Ltd\n" + self.BASE, name="Larkspur Ridge Capital")

    def test_two_net_amounts(self):
        text = "Acme Securities Ltd\n" + self.BASE + "Revised net amount: USD 999,000.00\n"
        self.refused(text)
        self.refused(text, net_amount="999000.00")
        text = "Acme Securities Ltd\n" + self.BASE + "Net amount in your record: USD 999,000.00\n"      # clear: theirs is the first
        self.assertIsNone(problem_with(r(*A, "USD", "1000000.00"), text))
        self.refused(text, net_amount="999000.00")

    def test_principal_and_date(self):
        self.refused("Acme Securities Ltd\nOur ref: AC-771\nYour ref: LRC-T-7001\nPrincipal: USD 1,000,000.00\n")
        self.refused("Acme Securities Ltd\nDate 2026-12-01\n" + self.BASE, confirmation_number="2026-12-01")


class Values(unittest.TestCase):
    def test_numbers(self):
        for token, want in (("9,600,000.00", "9600000"), ("9.600.000,00", "9600000"), ("9 600 000,5", "9600000.5"), ("9'600'000.00", "9600000"), ("9600", "9600"),
                            ("9.600", "9600"), ("0,25", "0.25"), ("96,00.000", None), ("1,234.567", None), ("01.12.2026", None), ("1.23.45", None), ("12,34,56", None)):
            self.assertEqual(parse_number(token), Decimal(want) if want else None, token)

    def test_clean_reading(self):
        good = r(*A, "usd", "1000000.00")
        self.assertEqual(clean_reading(good)["currency"], "USD")
        self.assertEqual(clean_reading(dict(good, trade_ref=None))["trade_ref"], "")
        for bad in (None, "{", [], {}, dict(good, net_amount=None), dict(good, counterparty_name=["x"]), {k: v for k, v in good.items() if k != "currency"}):
            self.assertIsNone(clean_reading(bad))
        for amount in ("", "abc", "-5", "0", "1,000", "NaN", "1e6"):
            self.assertIsNotNone(problem_with(dict(good, currency="USD", net_amount=amount), "Acme Securities Ltd\n" + Traps.BASE))


if __name__ == "__main__":
    unittest.main()
