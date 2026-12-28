"""The agent. Python 3.9+, standard library only.

    python3 agent.py investigate [--only TC-0305] [--limit 20] [--verbose]     Part A: the breaks list_breaks gives
    python3 agent.py process [--limit 20] [--verbose]                          Part B: every confirmation of the batch

Models read messages, choose look-ups and name causes. Code checks what they say and takes every decision:
reading.py (can the reading be trusted?), policy.py (the outcome), verify.py (does the record show the cause?).
"""
import argparse
import json
import os
import sys
from decimal import Decimal

import policy
import reading as reader
from clients import McpClient, McpError, call_model, clean_calls, with_retries
from investigation import FINDING, Investigation

HERE = os.path.dirname(os.path.abspath(__file__))
READ_ATTEMPTS = 2           # a refused reading gets one more try, with the reason


class Session:
    """What one run shares: the MCP connection, the settings, and whether everything was recorded.
    The MCP server remembers approvals and outcomes, so one run keeps one connection."""

    def __init__(self, limit, verbose):
        self.limit, self.verbose, self.mcp, self.all_recorded = limit, verbose, McpClient(), True
        self.tools = self.mcp.tools()

    def trace(self, line):
        if self.verbose:
            print(f"    {line}", flush=True)

    def reconnect(self):
        self.mcp.close()
        self.mcp = McpClient()

    def record(self, tool, arguments):
        """Records an outcome or a finding. -> True when the service took it."""
        result = self.mcp.call(tool, arguments)
        if result.get("ok") is not True:
            print(f"{arguments['confirmation_id']}: {tool} was not recorded: {result.get('error')}", file=sys.stderr)
        return result.get("ok") is True


# ---------------------------------------------------------------- Part A
def investigate(brk, session):
    """One break: one finding on record."""
    if session.verbose:
        print(f"{brk['confirmation_id']} {brk['reason_code']}", flush=True)
    inv = Investigation(brk, session.mcp, session.tools, session.limit, trace=session.trace)
    try:
        finding = inv.run()
    except Exception as e:                                       # whatever happens, the break gets its finding
        print(f"{inv.id}: {type(e).__name__}: {e}", file=sys.stderr)
        finding = inv.no_cause("the investigation failed")
        if isinstance(e, McpError):
            session.reconnect()
    recorded = session.record(FINDING, finding)
    session.all_recorded &= recorded
    print(f"{inv.id}  {finding['cause_code']}  {', '.join(finding['evidence']) or '-'}  "
          f"look-ups {inv.lookups}/{session.limit}, check look-ups {len(inv.checked)}, refused calls {inv.refused}, "
          f"causes not shown {inv.rejected or 0}, model errors {inv.model_errors}" + ("" if recorded else "  NOT RECORDED"), flush=True)


def investigate_all(session, only=None):
    breaks = session.mcp.call("list_breaks", {})["breaks"]
    if only and only not in [b["confirmation_id"] for b in breaks]:
        raise SystemExit(f"{only} is not in the list of breaks")
    for brk in sorted(breaks, key=lambda b: b["received_at"]):
        if only in (None, brk["confirmation_id"]):
            investigate(brk, session)


# ---------------------------------------------------------------- Part B
def read_message(confirmation, trace):
    """-> (the model's last reading or None, why it cannot be trusted or None)"""
    reading, problem = None, None
    for _ in range(READ_ATTEMPTS):
        messages = reader.reading_messages(confirmation["text"], problem)
        reply, _ = with_retries(lambda: call_model(confirmation["confirmation_id"], messages, [reader.SUBMIT_READING], kind="read"), trace)
        if reply.get("error"):
            return reading, "the model did not answer"
        answers = [c["arguments"] for c in clean_calls(reply) if c["name"] == "submit_reading"]
        reading = reader.clean_reading(answers[0]) if len(answers) == 1 else None
        problem = reader.problem_with(reading, confirmation["text"]) if reading else "the model gave no complete reading"
        trace(f"read {reading}" + (f"  REFUSED: {problem}" if problem else ""))
        if not problem:
            break
    return reading, problem


def original_of(reading, earlier):
    """The ID of the earliest confirmation of this batch with the same sender and number, or None.
    One that could not be read still counts: then its message is searched for the name and the number."""
    for confirmation, its_reading, problem in earlier:
        if problem:
            text = reader.plain(confirmation["text"])
            same = all(reader.places(reader.plain(reading[f]), text) for f in ("counterparty_name", "confirmation_number"))
        else:
            same = all(policy.same_text(reading[f], its_reading[f]) for f in ("counterparty_name", "confirmation_number"))
        if same:
            return confirmation["confirmation_id"]
    return None


def approved_by_human(confirmation, reading, usd, session):
    summary = (f"Affirm {confirmation['confirmation_id']}? {reading['counterparty_name']}, net amount {reading['currency']} "
               f"{Decimal(reading['net_amount']):,.2f}, which is USD {usd:,.2f}: over the approval limit of USD {policy.APPROVAL_LIMIT_USD:,.2f}. "
               f"Our trade: {reading['trade_ref']}. Checks 1 to 8 of the policy passed.")
    session.trace(f"asks the Operations Controller: {summary}")
    return session.mcp.call("ask_human", {"confirmation_id": confirmation["confirmation_id"], "summary": summary}).get("approved") is True


def decide(confirmation, reading, earlier, session):
    """Policy sections 3 to 6 for a reading that can be trusted. -> (the Decision, the amount in USD)"""
    decision = policy.check(reading, lambda r: original_of(r, earlier), session.mcp.call)
    if decision.reason_code:
        return decision, None
    usd = policy.to_usd(Decimal(reading["net_amount"]), reading["currency"])
    if policy.needs_approval(usd):
        if not approved_by_human(confirmation, reading, usd, session):
            return policy.Decision("HUMAN_DECLINED", f"USD {usd:,.2f} is over the limit of USD {policy.APPROVAL_LIMIT_USD:,.2f} and the "
                                                     f"Operations Controller did not say yes. {decision.note}"), usd
        return decision._replace(note=f"{decision.note} USD {usd:,.2f} is over the limit; the Operations Controller said yes."), usd
    return decision._replace(note=f"{decision.note} USD {usd:,.2f} is not over the limit."), usd


def process_one(confirmation, earlier, session):
    """One confirmation: one outcome on record. -> the break to investigate, or None"""
    cid, reading, problem = confirmation["confirmation_id"], None, "it was not processed"
    if session.verbose:
        print(cid, flush=True)
    try:
        reading, problem = read_message(confirmation, session.trace)
        if problem:
            decision, usd = policy.Decision("CANNOT_READ", f"The message could not be read with confidence: {problem}."), None
        else:
            decision, usd = decide(confirmation, reading, earlier, session)
    except Exception as e:                                       # when anything fails, a person looks at it: never an affirmation
        print(f"{cid}: {type(e).__name__}: {e}", file=sys.stderr)
        decision, usd = policy.Decision("CANNOT_READ", f"The checks could not be completed ({type(e).__name__}). Please process it by hand."), None
        if isinstance(e, McpError):
            session.reconnect()
    earlier.append((confirmation, reading, problem))

    if decision.reason_code:
        recorded = session.record("raise_break", {"confirmation_id": cid, "reason_code": decision.reason_code, "note": decision.note})
    else:
        recorded = session.record("affirm_confirmation", {"confirmation_id": cid, "note": decision.note, "net_amount_usd": f"{usd:.2f}",
                                                          "approval_limit_usd": f"{policy.APPROVAL_LIMIT_USD:.2f}"})
    session.all_recorded &= recorded
    print(f"{cid}  {decision.reason_code or 'AFFIRMED'}  {decision.note}" + ("" if recorded else "  NOT RECORDED"), flush=True)
    if not recorded or decision.reason_code not in policy.INVESTIGATED:
        return None
    original = next((dict(r or {}, confirmation_id=c["confirmation_id"]) for c, r, _ in earlier if c["confirmation_id"] == decision.original_id), None)
    return dict(confirmation, reason_code=decision.reason_code, reading=reading, earlier_confirmation=original)


def process_all(session):
    confirmations = session.mcp.call("list_confirmations", {})["confirmations"]
    earlier, breaks = [], []
    for confirmation in sorted(confirmations, key=lambda c: c["received_at"]):
        brk = process_one(confirmation, earlier, session)
        if brk:
            breaks.append(brk)
    for brk in breaks:                                           # last, so that nothing here can cost an outcome
        investigate(brk, session)


# ---------------------------------------------------------------- the command
def submitted_limit():
    """The limit stated in submission.json is the limit enforced."""
    with open(os.path.join(HERE, "submission.json"), encoding="utf-8") as f:
        return int(json.load(f)["tool_call_limit"])


def main():
    parser = argparse.ArgumentParser(description="Processes trade confirmations and investigates breaks.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("investigate", "investigate the breaks that list_breaks gives"), ("process", "process every confirmation, then investigate the breaks")):
        p = commands.add_parser(name, help=text)
        p.add_argument("--limit", type=int, choices=range(6, 21), metavar="6-20", help="look-up limit, instead of submission.json's")
        p.add_argument("--verbose", action="store_true", help="show every step")
        if name == "investigate":
            p.add_argument("--only", metavar="ID", help="one break only")
    a = parser.parse_args()
    session = Session(a.limit or submitted_limit(), a.verbose)
    try:
        if a.command == "process":
            process_all(session)
        else:
            investigate_all(session, a.only)
    finally:
        session.mcp.close()
    return 0 if session.all_recorded else 1


if __name__ == "__main__":
    sys.exit(main())
