"""The policy's checks on one confirmation (policy.md sections 3 to 7), in its order. No model is involved.

Uses the policy's defaults for the tolerance and the approval limit. Check 5 (agreed currency) and the terms of the
agreements belong to Part C, which is not built.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple, Optional

USD_RATES = {"USD": Decimal("1.00"), "EUR": Decimal("1.08"), "GBP": Decimal("1.27")}
TOLERANCE = Decimal("0.0010")               # of our amount, up or down
APPROVAL_LIMIT_USD = Decimal("10000000.00")
CENT = Decimal("0.01")
INVESTIGATED = ("DUPLICATE", "COUNTERPARTY_NOT_FOUND", "NO_TRADE_REF", "TRADE_INVALID", "AMOUNT_MISMATCH")


class Decision(NamedTuple):
    reason_code: Optional[str]              # None: checks 1 to 8 passed
    note: str
    original_id: Optional[str] = None       # for a DUPLICATE


class LookupFailed(Exception):
    """Our records could not be read, so nothing can be affirmed."""


def same_text(a, b):
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def to_usd(amount, currency):
    return (amount * USD_RATES[currency]).quantize(CENT, ROUND_HALF_UP)


def needs_approval(usd):
    return usd > APPROVAL_LIMIT_USD


def check(reading, find_original, lookup):
    """Checks 1 to 8. The first that fails decides.

    reading         a reading that passed reading.problem_with
    find_original   reading -> the ID of the earlier confirmation it duplicates, or None
    lookup          lookup(tool, arguments) -> the result
    """
    def find(tool, key, **arguments):
        result = lookup(tool, arguments)
        if result.get("found") is True:
            return result[key]
        if result.get("found") is False:
            return None
        raise LookupFailed(f"{tool}: {result.get('error', 'unclear answer')}")

    name, ref, currency = reading["counterparty_name"], reading["trade_ref"], reading["currency"]
    amount = Decimal(reading["net_amount"])

    if currency not in USD_RATES:
        return Decision("CURRENCY_NOT_SUPPORTED", f"The confirmation is in {currency}; we settle in {', '.join(USD_RATES)}.")

    original_id = find_original(reading)
    if original_id:
        return Decision("DUPLICATE", f"{name} already sent confirmation number {reading['confirmation_number']}: see {original_id}.", original_id)

    counterparty = find("lookup_counterparty", "counterparty", name=name)
    if not counterparty:
        return Decision("COUNTERPARTY_NOT_FOUND", f"'{name}' is not a name on the counterparty list.")
    if counterparty["status"] != "active":
        code = "COUNTERPARTY_SUSPENDED" if counterparty["status"] == "suspended" else "COUNTERPARTY_INACTIVE"
        return Decision(code, f"{name} ({counterparty['counterparty_id']}) is {counterparty['status']}. {counterparty.get('status_note') or ''}".strip())

    if not ref:
        return Decision("NO_TRADE_REF", "The confirmation quotes no trade reference of ours.")
    trade = find("get_trade", "trade", trade_ref=ref)
    if not trade:
        return Decision("TRADE_INVALID", f"{ref} is not in our trade records.")
    if trade["counterparty_id"] != counterparty["counterparty_id"]:
        return Decision("TRADE_INVALID", f"{ref} is a trade with {trade['counterparty_id']}, not with {counterparty['counterparty_id']}.")
    if trade["status"] != "open":
        return Decision("TRADE_INVALID", f"{ref} is {trade['status']}, not open.")
    if trade["currency"] != currency:
        return Decision("TRADE_INVALID", f"{ref} is in {trade['currency']}; the confirmation is in {currency}.")

    ours = Decimal(trade["net_amount"])
    difference, allowed = abs(amount - ours), ours * TOLERANCE
    compared = f"confirmation {currency} {amount:,.2f}, our record {currency} {ours:,.2f} ({ref}), difference {difference:,.2f}, allowed {allowed:,.2f}"
    if difference > allowed:
        return Decision("AMOUNT_MISMATCH", f"Net amounts differ by more than the tolerance: {compared}.")
    return Decision(None, f"Matches our record: {compared}.")
