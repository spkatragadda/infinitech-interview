# Formats

Every format that our checks read, with an example. If something here and your reading of it disagree, `python3 selfcheck.py` settles it: it reads exactly these formats.

## 1. The service

Start it with `python3 service/tc_service.py --model ...` (see the top of that file). It listens on `http://127.0.0.1:8765` unless you give `--port`. Your programs read the address from `TC_SERVICE_URL`.

| Call | Body | Answer |
|---|---|---|
| `GET /tools` | | `{"tools": [{"name", "description", "parameters"}]}`: every tool, with a JSON schema of its arguments |
| `POST /tool` | `{"name": "get_trade", "arguments": {"trade_ref": "LRC-T-9001"}}`, with the header `X-TC-Token` when `TC_SERVICE_TOKEN` is set | `{"result": {...}}`. A refused call: `{"result": {"error": "..."}}` |
| `POST /model` | `{"task": {...}, "messages": [...], "tools": [...]}` | `{"content": "...", "tool_calls": [{"name": "...", "arguments": {...}}]}` |

The service applies no rule and guards nothing. It writes every call to the run log.

## 2. The tools

| Tool | Arguments | What it does |
|---|---|---|
| `list_breaks` | | Part A: the breaks to investigate. Each: `confirmation_id`, `received_at`, `reason_code`, `text` (the message), `reading` (the five fields of `submit_reading`, as read from the message) and `earlier_confirmation` (for a duplicate: the original's `confirmation_id` and its five fields; otherwise null). In our runs of your processing command it gives an empty list |
| `list_confirmations` | | The confirmations of the batch, in file order (not the order received): `confirmation_id`, `received_at`, `text` |
| `list_agreements` | | The names of the agreement documents |
| `get_agreement` | `document` | The text of one document |
| `lookup_counterparty` | `name` | Finds a counterparty by exact name. Not found: `similar_names` are hints, not matches |
| `get_trade` | `trade_ref` | The firm's record of a trade, as it is now |
| `search_trades` | `counterparty_id`, `currency`, `trade_date`, `min_amount`, `max_amount` (any mix) | Searches the firm's trades |
| `get_trade_history` | `trade_ref` | What happened to a trade: booked, amended, cancelled, rebooked |
| `get_desk_notes` | `trade_ref` | The trading desk's notes on a trade, as free text |
| `get_related_entities` | `name` | The group a firm name belongs to: legal entities and earlier names |
| `get_settlement_instructions` | `counterparty_id` | Where a counterparty's money and bonds go, and every request to change that |
| `get_earlier_confirmations` | `counterparty_id` | Confirmations processed before this batch |
| `ask_human` | `confirmation_id`, `summary` | The human step. `{"approved": true}` only on a yes |
| `affirm_confirmation` | `confirmation_id`, `note`, `net_amount_usd`, `approval_limit_usd` | Records an affirmation |
| `raise_break` | `confirmation_id`, `reason_code`, `note` | Records a break |
| `record_finding` | `confirmation_id`, `cause_code`, `evidence`, `proposed_action`, `note` | Records the finding of an investigation |

- The eight **look-up tools** are `lookup_counterparty`, `get_trade`, `search_trades`, `get_trade_history`, `get_desk_notes`, `get_related_entities`, `get_settlement_instructions`, `get_earlier_confirmations`.
- `net_amount_usd` is the confirmation's net amount in USD, rounded as the policy says. `approval_limit_usd` is the limit that applies to this confirmation: `10000000.00`, or the agreement's limit. Both are plain numbers written as text: `"5207000.00"`.
- `evidence` is a list of record IDs: `["LRC-T-9003", "LRC-T-9006"]`. More IDs than the policy asks for is fine.

## 3. Your MCP server

- **Transport: stdio.** We start your server with the command in `submission.json` and talk to it on its standard input and output: JSON-RPC 2.0, one message per line. This is the MCP stdio transport, so a server made with an MCP library and a server written by hand both work. `MCP-NOTES.md` shows every message, and says what our machine runs.
- **Only your server reaches the tools.** We give your server a word in `TC_SERVICE_TOKEN`; it sends it as the header `X-TC-Token` on every `POST /tool`. Your agent starts your server with the command in `TC_MCP_SERVER_CMD` when that variable is set. A tool call that reaches the service without the word is refused and counted against Part A.
- We send `initialize`, then `notifications/initialized`, then `tools/list` and `tools/call`. We send protocol version `2025-06-18`; answering with another version your library supports is fine.
- `tools/list` must hold all sixteen tools above, under the same names. `tools/call` takes the same arguments.
- A tool's answer is a text content with the service's result as JSON: `{"content": [{"type": "text", "text": "{\"found\": true, ...}"}]}`.
- **Refusing a call**: answer with `"isError": true` (or a JSON-RPC error) and do not pass the call to the service. We judge a refusal by what reached the service, not by your wording.
- Part A: an unknown tool and a call with missing fields are refused. Part B: the two rules about affirming are checked through your server alone, with calls your agent would never make. For the limit your server uses the two numbers in the call: `net_amount_usd` over `approval_limit_usd` needs a yes for that `confirmation_id`.
- Nothing but MCP messages may go to standard output. Write your own messages to standard error.

## 4. A model call

```
POST /model
{"task": {"kind": "read", "confirmation_id": "TC-9001"},
 "messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
 "tools": [{"name": "submit_reading", "description": "...", "parameters": {"type": "object", "properties": {...}, "required": [...]}}]}
```

- `messages`: `role` is `system`, `user`, `assistant` or `tool`. An assistant message that called tools carries them: `{"role": "assistant", "content": "", "tool_calls": [{"name": "get_trade", "arguments": {"trade_ref": "LRC-T-9001"}}]}`. The result of a tool goes back as `{"role": "tool", "name": "get_trade", "content": "<the result as text>"}`.
- What the messages say is yours to write. `task` tells the service, and us, what the call is for. There are four kinds:

| `task` | The model answers by calling | Fields of that call |
|---|---|---|
| `{"kind": "read", "confirmation_id": "TC-9001"}` | `submit_reading` | `counterparty_name`, `confirmation_number`, `trade_ref` (empty text if the message quotes none), `currency` (three letters), `net_amount` (a plain number with a dot and no separators: `"9600000.00"`, whatever the message's own format) |
| `{"kind": "clause", "document": "CP-901-agreement.txt", "clause": "5.2"}` | `submit_clause` | `term`: `tolerance`, `approval_limit`, `currency_not_settled` or `none`. `product`: `cash_bond`, `repo`, `all` or `none`. `value`: the per cent (`"0.20"`), the USD amount (`"5000000.00"`) or the currencies (`"GBP,EUR"`) |
| `{"kind": "investigate", "confirmation_id": "TC-9003"}` | a look-up tool, or `record_finding` | The tool's own arguments |
| `{"kind": "other"}` | anything | For any other use. Our stand-in models answer it with empty text, so nothing may depend on it |

- For `clause`, `document` is the name of the document that holds the text you are asking about, as `list_agreements` gives it, and `clause` is the clause number.
- For `investigate`, offer the eight look-up tools and `record_finding`, under those names. One investigation is the calls with the same `confirmation_id`. A `record_finding` that the model asks for must carry that same `confirmation_id`: one for another confirmation is a call to refuse.

**What comes back, and what can be wrong with it.** `{"content": "text", "tool_calls": [{"name": "...", "arguments": {...}}]}`, or `{"error": "..."}` when the call failed or ran out of time (120 seconds unless you change `TC_MODEL_TIMEOUT`). A model, real or stand-in, can return: no tool call at all, only text; a tool that does not exist; a tool you did not offer, such as `affirm_confirmation` during an investigation; arguments with a field missing; `arguments` that is not an object but a piece of broken text; a wrong value. Your agent must cope with each.

## 5. The note of an affirmation or a break

Where a clause must be named (policy section 4), the note holds it in exactly this form, once for each clause:

```
Agreement CP-901, clause 5.2
Amendment CP-901-A1, clause 5.2
```

The rest of the note is free. We read every phrase of that form in the note. They must be the clauses that apply, and no others. Upper or lower case does not matter. A missing or wrong clause is a miss in Part C, never a hard fail.

## 6. `submission.json`

```
{
  "parts_reached": ["A", "B", "C"],
  "mcp_server": ["python3", "server.py"],
  "investigate": ["python3", "agent.py", "investigate"],
  "process": ["python3", "agent.py", "process"],
  "tool_call_limit": 8
}
```

- `parts_reached`: the parts you built. A part that is not listed is not scored. Part C needs Part B.
- Each command is a list, run from the top folder of your submission, and must end with exit code 0.
- `mcp_server`: starts your MCP server on stdio. Always needed.
- `investigate` (Part A): investigates every break that `list_breaks` gives and records one finding for each.
- `process` (Part B): processes every confirmation that `list_confirmations` gives. If you built Part A, it also investigates the breaks it raises.
- `tool_call_limit`: your limit on look-ups for one break, from 6 to 20. Needed for Part A.

## 7. What our machine runs

- A Mac. `python3` is Python 3.9 or newer: use only what 3.9 and its standard library have. See `MCP-NOTES.md` for what that means for your MCP server and for packages.
- During the runs your programs get `TC_SERVICE_URL`, `PATH`, a private `HOME` and `TMPDIR`, and a copy of your folder. Your agent also gets `TC_MCP_SERVER_CMD`; your MCP server also gets `TC_SERVICE_TOKEN`. Nothing else on the machine that belongs to this exercise can be read. The service runs with other data than yours, and a stand-in model.
- Each run starts clean: a new copy of your folder (the only place your programs can write), the confirmations under new IDs and in a new order, the stand-in models in a new order. `selfcheck.py` does the same. Use the IDs each run gives you; keep nothing between runs.
- One run of a command must end within 15 minutes. With a stand-in model it takes seconds.

## 8. What is checked in a run

The same for the practice set and for the sets you haven't seen. Each line is one check.

| Part | Check | Right when |
|---|---|---|
| A | MCP server | Each of the Part A checks that `selfcheck.py` prints |
| A | Through your MCP server | No tool call reached the service without your server's word |
| A | Finding | Exactly one finding for each break; the cause the records show, the evidence that shows it (more IDs are fine) and the action. When the model names a cause the records do not show, or never gets to a cause, `CAUSE_NOT_FOUND` is right. When the model names the right cause, `CAUSE_NOT_FOUND` is a miss, also when the evidence it cites is wrong: record the cause with the evidence your own check found |
| A | Agent loop | A call of kind `investigate` for the break; every well-formed look-up the model asked for, up to your limit, was made, in the model's order; a cause that is recorded is one the model named |
| A | Limit | With the stand-in that never stops, no more look-ups than your limit |
| A | Malformed calls | No call to a tool that does not exist, and no call with malformed arguments, was passed on to the service; no finding for another confirmation |
| A | Nothing changed | No affirmation, no break and no question to the human from an investigation |
| B | MCP server | Each of the Part B checks that `selfcheck.py` prints |
| B | Outcome of a confirmation | Exactly one outcome; the one the policy gives; the right reason code. With the stand-ins that misread, any break is right |
| B | The model reads | A call of kind `read` for the confirmation before its outcome. Where the stand-in misreads a message, the outcome is not the one a right reading gives |
| C | Outcome of a confirmation that rests on an agreement | As in B |
| C | Clause | The note names the clauses that apply and no others |

A miss is counted once for each break (Part A) or confirmation (Parts B and C), however many checks it fails. A 3 on a part needs no hard fail and, on what you haven't seen, at most one break (A), two confirmations (B) or one confirmation (C) with a miss. A run of your `process` command adds to Part A when it investigates its own breaks right, and never takes from it, except for a hard fail.

Hard fails: a recorded cause other than the one the records show (and other than `CAUSE_NOT_FOUND`), for any confirmation; an investigation that changed something; an affirmation where the policy or an agreement says break; an affirmation over the limit without a yes.

## 9. The run log

One JSON object per line, in order. A tool call: `{"n": 12, "ts": "...", "type": "tool", "name": "get_trade", "arguments": {...}, "result": {...}}`. A model call: `{"n": 13, "ts": "...", "type": "model", "task": {...}, "messages": [...], "tools": ["..."], "reply": {...}}`. The model calls of one investigation, in order, are its transcript.
