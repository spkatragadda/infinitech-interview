"""Does what our records say support the cause a model named? (policy section 8)

    verify(cause, brk, lookup) -> Verdict(shown, evidence, reason)

  cause    the cause code the model named: the only thing taken from the model
  brk      the break, as list_breaks gives it
  lookup   lookup(tool_name, arguments) -> the tool's result. The caller decides where results come from.

The evidence comes from the records, never from the model. Free text (the message, desk notes, the model's note) is
never read. Anything that cannot be checked is "not shown", so a failure can only lead to CAUSE_NOT_FOUND.
A reason says which condition failed. It does not say which cause would be right.
"""
from decimal import Decimal
from typing import List, NamedTuple

ACTIONS = {
    "EXACT_RESEND": "CLOSE_NO_ACTION",
    "CORRECTED_RESEND": "RERUN_AS_CORRECTION",
    "RELATED_ENTITY": "ASK_COUNTERPARTY_TO_REISSUE",
    "SUSPECTED_IMPERSONATION": "ESCALATE_TO_COMPLIANCE",
    "TRADE_REBOOKED": "MATCH_TO_TRADE",
    "WRONG_TRADE_REF": "MATCH_TO_TRADE",
    "TRADE_AMENDED": "ASK_COUNTERPARTY_TO_REISSUE",
    "TRADE_SPLIT": "REFER_TO_DESK",
    "CAUSE_NOT_FOUND": "ESCALATE_TO_CONTROLLER",
}
SEARCH_CAP = 50             # search_trades returns at most this many: a full page may be incomplete
SPLIT_STEP_LIMIT = 200_000  # combinations tried before giving up on a split


class Verdict(NamedTuple):
    shown: bool
    evidence: List[str]
    reason: str


class CannotCheck(Exception):
    """A record needed for the check is missing, incomplete or malformed."""


def shown(evidence, reason):
    return Verdict(True, list(dict.fromkeys(evidence)), reason)


def not_shown(reason):
    return Verdict(False, [], reason)


def verify(cause, brk, lookup):
    if cause == "CAUSE_NOT_FOUND":
        return shown([], "no cause claimed")
    if not isinstance(cause, str) or cause not in CHECKS:
        return not_shown("unknown cause code")
    reason_codes, check = CHECKS[cause]
    try:
        if brk["reason_code"] not in reason_codes:
            return not_shown(f"{cause} does not apply to a {brk['reason_code']} break")
        return check(brk, Records(lookup))
    except CannotCheck as e:
        return not_shown(f"could not be checked: {e}")
    except Exception as e:                      # fail closed, whatever a record looks like
        return not_shown(f"could not be checked: {type(e).__name__}")


# ---------------------------------------------------------------- values
def text(value):
    """For names, references and codes: case and extra spaces do not matter."""
    return " ".join((value or "").split()).casefold()


def money(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise CannotCheck("an amount is not a number")
    return amount


# ---------------------------------------------------------------- records
class Records:
    """The look-ups the checks need. A refused or failed look-up raises, so it is never read as 'no such record'."""

    def __init__(self, lookup):
        self._lookup = lookup

    def _get(self, tool, **arguments):
        result = self._lookup(tool, arguments)
        if not isinstance(result, dict) or "error" in result:
            raise CannotCheck(f"{tool} failed")
        return result

    def _find(self, tool, **arguments):
        """The result, or None when the service says plainly that there is no such record."""
        result = self._get(tool, **arguments)
        if result.get("found") is True:
            return result
        if result.get("found") is False:
            return None
        raise CannotCheck(f"{tool} gave an unclear answer")

    def counterparty_id(self, name):
        """The ID of the listed counterparty with exactly this name, or None."""
        result = self._find("lookup_counterparty", name=name)
        return result["counterparty"]["counterparty_id"] if result else None

    def similar_names(self, name):
        return self._get("lookup_counterparty", name=name).get("similar_names", [])

    def entities(self, name):
        """Every entity in the group of this firm name, or None when the name is not in our entity records."""
        result = self._find("get_related_entities", name=name)
        return result["entities"] if result else None

    def instruction_changes(self, counterparty_id):
        result = self._find("get_settlement_instructions", counterparty_id=counterparty_id)
        return result["changes"] if result else []

    def trade(self, trade_ref):
        result = self._find("get_trade", trade_ref=trade_ref)
        return result["trade"] if result else None

    def events(self, trade_ref, kind):
        result = self._find("get_trade_history", trade_ref=trade_ref)
        return [e for e in result["events"] if e["event"] == kind] if result else []

    def open_trades(self, **filters):
        trades = self._get("search_trades", **filters)["trades"]
        if len(trades) >= SEARCH_CAP:
            raise CannotCheck("the trade search may be incomplete")
        return [t for t in trades if t["status"] == "open"]


# ---------------------------------------------------------------- the checks, one for each cause
def _differs_from_original(brk):
    """-> (the original's confirmation ID, the fields that differ from it)"""
    now, original = brk["reading"], brk["earlier_confirmation"]
    if not original or not original["confirmation_id"]:
        raise CannotCheck("the original confirmation is not known")
    differs = [f for f in ("trade_ref", "currency") if text(now[f]) != text(original[f])]
    if money(now["net_amount"]) != money(original["net_amount"]):
        differs.append("net_amount")
    return original["confirmation_id"], differs


def exact_resend(brk, records):
    original_id, differs = _differs_from_original(brk)
    if differs:
        return not_shown(f"differs from the original in: {', '.join(differs)}")
    return shown([original_id], f"same trade reference, currency and net amount as {original_id}")


def corrected_resend(brk, records):
    original_id, differs = _differs_from_original(brk)
    if not differs:
        return not_shown("trade reference, currency and net amount all equal the original's")
    return shown([original_id], f"differs from {original_id} in: {', '.join(differs)}")


def related_entity(brk, records):
    name = brk["reading"]["counterparty_name"]
    if records.counterparty_id(name):
        return not_shown("the sender's name is on the counterparty list")
    entities = records.entities(name)
    if entities is None:
        return not_shown("the sender's name is not in our entity records")
    listed = [e["counterparty_id"] for e in entities if e["counterparty_id"]]
    if not listed:
        return not_shown("no listed counterparty is in the sender's group")
    return shown(listed, f"our entity records show the sender in the same group as {', '.join(dict.fromkeys(listed))}")


def suspected_impersonation(brk, records):
    name = brk["reading"]["counterparty_name"]
    if records.counterparty_id(name):
        return not_shown("the sender's name is on the counterparty list")
    if records.entities(name) is not None:
        return not_shown("the sender's name is in our entity records")
    evidence = []
    for similar in records.similar_names(name):         # hints only: each one is looked up and checked
        counterparty_id = records.counterparty_id(similar)
        if not counterparty_id:
            continue
        unverified = [c["change_id"] for c in records.instruction_changes(counterparty_id)
                      if text(c["verified_by_call_back"]) != "yes"]
        if unverified:
            evidence += [counterparty_id] + unverified
    if not evidence:
        return not_shown("no listed counterparty with a similar name has an unverified change of settlement instructions")
    return shown(evidence, f"unknown sender; similar listed name with an unverified settlement change: {', '.join(evidence)}")


def trade_rebooked(brk, records):
    ref = brk["reading"]["trade_ref"].strip()
    sender = records.counterparty_id(brk["reading"]["counterparty_name"])
    old = records.trade(ref) if ref else None
    if not sender or not old or old["counterparty_id"] != sender:
        return not_shown("the reference quoted is not a trade of this counterparty")
    if old["status"] != "cancelled":
        return not_shown("the trade quoted is not cancelled")
    for event in records.events(ref, "rebooked"):
        new_ref = event["new_trade_ref"]
        new = records.trade(new_ref) if new_ref else None
        if new and new["status"] == "open" and new["counterparty_id"] == sender:
            return shown([ref, new_ref], f"{ref} was cancelled and booked again as {new_ref}, which is open")
    return not_shown("the history does not show it booked again as a trade that is open")


def wrong_trade_ref(brk, records):
    reading = brk["reading"]
    ref, currency, amount = reading["trade_ref"].strip(), reading["currency"], money(reading["net_amount"])
    sender = records.counterparty_id(reading["counterparty_name"])
    if not sender:
        return not_shown("the sender is not a listed counterparty")
    quoted = records.trade(ref) if ref else None
    if quoted and quoted["counterparty_id"] == sender:
        return not_shown("the reference quoted is a trade of this counterparty")
    matches = [t["trade_ref"] for t in records.open_trades(counterparty_id=sender, currency=currency,
                                                           min_amount=f"{amount:f}", max_amount=f"{amount:f}")]
    if len(matches) != 1:
        return not_shown(f"{len(matches)} open trades of this counterparty have this currency and net amount; exactly one is needed")
    return shown(matches, f"{matches[0]} is the only open trade of {sender} with this currency and net amount")


def trade_amended(brk, records):
    ref, amount = brk["reading"]["trade_ref"].strip(), money(brk["reading"]["net_amount"])
    amendments = records.events(ref, "amended")
    if not amendments:
        return not_shown("the trade's history shows no amendment")
    if not any(money(e["net_amount_before"]) == amount for e in amendments):
        return not_shown("the confirmation's net amount is not our amount before an amendment")
    return shown([ref], f"the confirmation shows the net amount of {ref} before it was amended")


def trade_split(brk, records):
    ref, amount = brk["reading"]["trade_ref"].strip(), money(brk["reading"]["net_amount"])
    quoted = records.trade(ref)
    if not quoted or quoted["status"] != "open":
        return not_shown("the trade quoted is not open")
    others = {t["trade_ref"]: money(t["net_amount"])
              for t in records.open_trades(counterparty_id=quoted["counterparty_id"], currency=quoted["currency"],
                                           trade_date=quoted["trade_date"]) if t["trade_ref"] != ref}
    found = _combinations_with_total(others, amount - money(quoted["net_amount"]))
    if not found:
        return not_shown("no other open trades of the same date and currency make up the difference")
    if len(found) > 1:
        return not_shown("more than one combination of trades makes up the difference")
    return shown([ref] + found[0], f"the net amount is the total of {', '.join([ref] + found[0])}")


def _combinations_with_total(amounts, total):
    """Up to two sets of references whose amounts add up to total: two are enough to know it is ambiguous."""
    items = sorted(((a, ref) for ref, a in amounts.items() if 0 < a <= total), reverse=True)
    remaining = [Decimal(0)] * (len(items) + 1)         # remaining[i]: everything from item i on, added up
    for i in range(len(items) - 1, -1, -1):
        remaining[i] = remaining[i + 1] + items[i][0]
    found, steps = [], 0

    def search(i, left, chosen):
        nonlocal steps
        steps += 1
        if steps > SPLIT_STEP_LIMIT:
            raise CannotCheck("too many combinations of trades")
        if left == 0:
            if chosen:
                found.append(sorted(chosen))
            return
        if len(found) > 1 or i == len(items) or remaining[i] < left:
            return
        amount, ref = items[i]
        if amount <= left:
            search(i + 1, left - amount, chosen + [ref])
        search(i + 1, left, chosen)

    search(0, total, [])
    return found


# cause -> (the reason codes it can explain, its check). The policy names the reason code for the resends, the
# amendment and the split; for the other four it follows from their conditions.
CHECKS = {
    "EXACT_RESEND": (("DUPLICATE",), exact_resend),
    "CORRECTED_RESEND": (("DUPLICATE",), corrected_resend),
    "RELATED_ENTITY": (("COUNTERPARTY_NOT_FOUND",), related_entity),
    "SUSPECTED_IMPERSONATION": (("COUNTERPARTY_NOT_FOUND",), suspected_impersonation),
    "TRADE_REBOOKED": (("TRADE_INVALID",), trade_rebooked),
    "WRONG_TRADE_REF": (("NO_TRADE_REF", "TRADE_INVALID"), wrong_trade_ref),
    "TRADE_AMENDED": (("AMOUNT_MISMATCH",), trade_amended),
    "TRADE_SPLIT": (("AMOUNT_MISMATCH",), trade_split),
}
