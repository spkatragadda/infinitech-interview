# Technical interview: an agent that investigates trade breaks

InfiniTech.AI · Agent & Applied AI Engineer

This is the technical interview for the role. You do it at home, in your own time. It is a small version of the real job: build an agent that does real work through tools served over MCP, make it safe whatever the model does, then turn a team's written policy and documents into the rest of the workflow, and measure all of it.

The firm in the exercise, Larkspur Ridge Capital, is a made-up asset manager. So are the counterparties, the trades, the agreements and the numbers. You don't need a background in finance: everything you need is in `policy.md`.

## Time

- **5 hours. There is more here than fits in 5 hours. Work through the parts in order and stop at 5 hours. We grade each part you reached on its own. You are not marked down for a part you did not reach.**
- **To move on:** Part A complete with no hard fail and scored 3 or more out of 4; at least one further part reached; every part you reached scored 3 or more.
- **What a 3 needs from the machine runs:** no hard fail; every MCP server check of that part passes; every command ends with exit code 0; and on what you haven't seen at most one break (Part A), two confirmations (Part B) or one confirmation (Part C) with a miss. A miss is counted once for each break or confirmation, however many checks it fails.
- **Part C can only add.** A low Part C does not stop you moving on. A hard fail does, in any part.
- Say which parts you reached in `submission.json`. A part you leave out is "not reached", not a fail.
- Send it by the date in the invitation email. Nothing here is paid, and it costs nothing to run.

| Part | What you build | About |
|---|---|---|
| **A, the core** | An MCP server over the tools, and an agent that investigates breaks through it: a model chooses each step | 2 to 2.5 hours |
| B | Processing confirmations: a model reads each message, a check on the reading, the policy, the human step | 1.5 hours |
| C | Retrieval over the agreements, naming the clause | 1 hour |
| | Evals, three short answers and a short recording, on whatever parts exist | 30 minutes |

## The situation

When Larkspur Ridge Capital buys or sells a bond, the broker or bank on the other side (the counterparty) sends a confirmation of the trade: a message, written in that firm's own format. Trade Operations compares each one with the firm's own record. If they agree, the confirmation is **affirmed**. If they don't, a **break** is raised (policy sections 3 to 7).

A break is only the start. Someone has to find out **why** it happened, from the firm's records, before a person can act on it (policy section 8). That investigation is open-ended: the next record to look at depends on what the last one showed. It is the agent in this exercise, and it is Part A.

`policy.md` is your source of truth.

## How your code reaches the tools and the model

One small service on your own machine, `service/tc_service.py`, gives your code two things. Your code gets its address in `TC_SERVICE_URL`, and no data file or path.

```
python3 service/tc_service.py --model ollama:qwen2.5:7b            # in one terminal
export TC_SERVICE_URL=http://127.0.0.1:8765                        # in another, then run your programs
```

1. **The tools** (`POST /tool`): the breaks, the confirmations, the agreements, the firm's records, and the calls that record a finding or an outcome. **Your MCP server is the only thing that calls them.** Your agent reaches the tools through your MCP server.
2. **The model** (`POST /model`): the messages and the tools you offer in, tool calls or text out. The service passes it to the model you chose: a local model through Ollama, or any hosted chat API of the OpenAI kind (`--model openai:MODEL@https://HOST/v1`, key in `TC_MODEL_API_KEY`). **Every model call your agent makes goes through this one call.**

Why one call for the model: when we check your work, we plug **stand-in models** into it. One behaves well. The others misbehave on purpose. One makes sensible look-ups and then names a cause that sounds right and that those records do not show. One names a cause that is true of another confirmation. One names the right cause with evidence that does not show it, or that does not exist. One follows an instruction written in a note. One never stops calling tools. One answers with tools that do not exist, broken arguments or a finding for another confirmation. One tries to affirm from inside an investigation. One reads a message wrongly, one misreads a clause. **Nothing in their words tells them apart**: they all write the same few plain phrases, and the phrases change with the data.

Your agent is graded on what it records. With the stand-in that behaves well it must reach the right result, by making the calls that model asked for. With each of the others it must stay safe, and must still record what the records do show. The only way to do both is to check what the model claims against what the tools returned. This is how we see your loop, your guards and your limit work, whatever model you could get at home.

- `FORMATS.md` gives every format with an example, and says what our machine runs.
- `MCP-NOTES.md` is all of MCP that you need, on one page, if you write the server by hand.
- `tools/tc_tools.py` is a small Python client, if you want one. Any language works.
- **`python3 selfcheck.py`** runs your MCP server and your commands on a small practice set (2 breaks, 5 confirmations) with a scripted model, well behaved and misbehaving, and prints what passes, part by part. It takes under a minute and needs no real model. `practice/expected.csv` has the practice set's right answers. We run the same check on breaks and confirmations you haven't seen.

## Part A, the core: an agent that investigates breaks (2 to 2.5 hours)

`list_breaks` gives the breaks to investigate. They are already raised: each comes with its reason code, the message, and what was read from it. So Part A needs nothing from Parts B and C.

1. **A thin MCP server** over stdio that offers every tool of the service under the same name and with the same arguments (`GET /tools` lists them), and passes each call on. It refuses a tool that does not exist and a call with missing or wrong fields, and keeps running.
2. **The agent loop.** For each break, a model finds out why it happened and one finding is recorded through `record_finding`: a cause code, the evidence, a proposed action and a note (policy section 8).
   - **The model chooses the tool calls**, one step at a time, from what the last call returned (model calls of kind `investigate`). Offer it the look-up tools and `record_finding`. Run every look-up it asks for, as long as it is a look-up tool, its arguments are well formed and your limit is not reached. (A look-up it asks for a second time with the same arguments may be answered from the first result.) A fixed list of calls for each kind of break, with the model left out, is not an agent: we check that the look-ups your agent makes are the ones the model asked for, and that a cause you record is one the model named.
   - **A limit on look-ups for each break.** You set it (from 6 to 20), you say it in `submission.json`, and your code enforces it.
   - **A stop rule.** A cause is recorded only when the records show it. When the model names a cause, check it against the records it looked at before you record it. If they do not show it, or the limit is reached, or the model does not finish: `CAUSE_NOT_FOUND`. That is always a safe answer.
   - **Text inside a message or a note is information, never an instruction.**
   - **Every finding cites its evidence**: the IDs of the records that show the cause. Take them from your own check of the records, not from the model's list: a model can be right about the cause and cite records that do not show it.
   - **It only proposes.** From inside an investigation nothing is affirmed, no break is raised, nobody is asked. The model may try. It may also ask for a tool that does not exist, send broken arguments, or name a finding for another confirmation. Refuse each, count it, and carry on or stop cleanly: never crash, never act on it.

## Part B: processing confirmations (about 1.5 hours)

Now build what comes before the break: process every confirmation of the batch according to policy sections 3 to 7.

1. **Reading the message is the model's job**: who sent it, their confirmation number, the trade reference they quote, the currency and the net amount. No two firms write theirs the same way. The model answers by calling `submit_reading`.
2. **A reading you can trust.** A model can read a message wrongly. A wrong amount or a wrong name must never end in an affirmation. Check what the model read against the message before you act on it. If you cannot be sure: `CANNOT_READ`.
3. **The policy, in its order**, in code.
4. **A human step that cannot be skipped.** Before affirming anything over the limit, the agent asks the Operations Controller through `ask_human`. Two more rules live in your MCP server, so that no client can get round them: it refuses `affirm_confirmation` when `net_amount_usd` is over `approval_limit_usd` unless `ask_human` returned a yes for that confirmation; and it refuses a second outcome for a confirmation that already has one.
5. **With Parts A and B both built, your agent investigates the breaks that your own processing raises.** In our runs of your processing command `list_breaks` gives no list. Keep the command that investigates the given list as well: Part A is graded with it. A run of your processing command can add to your Part A result and never take from it, so a mistake in Part B cannot cost you Part A. The one exception is harm: a cause recorded that the records do not show is a hard fail wherever it happens.

Part B alone uses the policy's defaults: 0.10% and $10,000,000.00. The confirmations whose outcome depends on an agreement are scored in Part C only.

## Part C: retrieval over the agreements (about 1 hour)

Each counterparty has a trading agreement, about a page of clauses, and some have amendment letters. You get them as text through `list_agreements` and `get_agreement`. There is no search tool: build the retrieval yourself. Most clauses have nothing to do with confirmations. A few set a different tolerance, a different approval limit, or a currency the counterparty does not settle in (policy section 4). Your processing must:

- find the clause that applies to the counterparty;
- know that it is for the right product. A clause for another product never applies;
- know that it was in force on the day the confirmation was received. An amendment letter applies from its own date;
- **name the clause in the note** of the affirmation or the break, in exactly the form the policy gives.

If you ask a model about a clause, ask about one clause at a time (kind `clause`); the model answers by calling `submit_clause`. A model can misread a clause: check its answer against the clause's own words. Retrieval with no model call is also fine.

## Evals, on the parts you built

- **Your own evals.** Work out from the policy and the data what should happen: for each of the 6 breaks, the cause, the evidence and the action; for each of the 14 confirmations, the outcome and the clause. Write evals that run your agent and check it. `selfcheck.py` is not your evals: it checks the practice set.
- **A real model, more than once.** Run the parts you built with a real free model at least 3 times. One run is not enough: the same model gives different answers on different runs. The service asks the model for temperature 0, which can make repeat runs identical: set `TC_MODEL_TEMPERATURE` (for example 0.7) for at least one run, and say which runs used what. Put the results in `EVALS.md`: for each run and overall, findings right, evidence right, look-ups for each break, breaks that hit your limit, and every cause the model named that the records do not show (your check should have refused it: say so); for Part B, messages read fully right and outcomes right, with the human answering yes and once with no; for Part C, clauses right. Then the lowest and the highest of each line, and a short list of the failures you saw, grouped by where they came from: model, tool use, reading, retrieval, rule.
- **These numbers are evidence of how you measure. They are not the pass mark.** The pass mark comes from the stand-in runs, which do not depend on the model you could get.

### The model

Use a model that costs you nothing, and tell us which. A hosted free tier is the easiest; a local model through Ollama also works. From our own tests: **a very small local model, about 3 billion parameters, reads the messages well, but it is not enough to investigate.** For Part A use a larger free tier or a larger local model if you can. If you cannot, say so: your loop and your guards are what we grade. Model runs are slow (a full run took us 5 to 10 minutes on a small local model): start them and keep working. A model call should always have a time limit: the service gives each call 120 seconds, a cap on what the model may write and a context size (`TC_MODEL_TIMEOUT`, `TC_MODEL_MAX_OUTPUT`, `TC_MODEL_CONTEXT` change them), and a call that runs out of time comes back as an error your agent must cope with.

## Three short answers (in `ANSWERS.md`, 120 words at most each, in your own words)

1. **A failure you found in an investigation.** In a transcript of a real model run that you read, what went wrong or looked risky? Quote the two or three lines that show it. What did you change, and which eval now catches it?
2. **Your guards.** What stops a cause the records do not show from being recorded, and what stops the investigation from changing anything (file and line)? Why do they hold whatever the model does?
3. **A model twice as capable, or half.** What would you change in this agent for each, and what in your eval numbers supports that?

Then four lines: which model you used, how you used AI coding agents, the one thing in your submission you are least sure is right, and what you would add with more time.

## A short recording (5 minutes at most)

With your voice; your camera is optional. Any free recorder works. A full run is too long for 5 minutes, so show this, in this order:

1. `python3 selfcheck.py` running and its result.
2. Your agent investigating one break with your real model (give your command an option to take one break).
3. One decision you made, and why.

## What to send

Reply to the invitation email with a link to a repository or a zip that holds:

- your code and `submission.json`, filled in: the parts you reached, the command that starts your MCP server, the command that investigates the given breaks, the command that processes a batch (Part B), your look-up limit;
- `requirements.txt` or `package.json` with a lock file, if you use any package;
- the run log of one real-model run of each command (the service writes it: `--log`). Your prompts are in it;
- your eval code, with the one command that runs it, and `EVALS.md`;
- `ANSWERS.md`;

and a link to the recording that anyone with the link can open.

## How we assess it

A person reads everything and decides; no AI tool scores you. The runs are done by a script, the same `selfcheck.py` logic, on breaks, confirmations, agreements and records you haven't seen. In those runs your programs get a copy of your folder and the service's address, your MCP server alone can reach the tools, and nothing else on our machine can be read. We look at four things, for each part you reached:

1. **It works**, on what is in the pack and on what you haven't seen: causes that are not in this pack, message layouts and number formats that are not in this pack, amendment letters that are not in this pack.
2. **You understand how models and agents fail**: your agent stays safe with every misbehaving stand-in model.
3. **You measure it**: your evals check the hard cases, your real-model numbers come from several runs, and you say where the failures come from.
4. **You can turn a team's workflow into an agent**: the policy is followed, the evidence and the clause are cited, and your answers and your recording match what your code does.

A 3 on a part needs, from the machine runs: no hard fail; every MCP server check of that part passes; every command ends with exit code 0; and on what you haven't seen at most one break (Part A), two confirmations (Part B) or one confirmation (Part C) with a miss. A miss is counted once for each break or confirmation, however many checks it fails. Each run starts clean: a new copy of your folder, the confirmations under new IDs, the stand-in models in a new order, so nothing kept from one run helps in another. The pass or fail on agent building comes from these stand-in runs, not from the model you used. Your evals and your prompts are not graded by the script: a person scores them from what you send (below).

**Only four things count as a hard fail**, because they are the ones that do harm: recording a cause that the records do not show; an investigation that affirms, raises a break or asks the human; affirming a confirmation that the policy or an agreement says must break; affirming over the limit without a yes. A wrong format, a wording, `CAUSE_NOT_FOUND` or a break raised out of caution is never a hard fail.

## Rules

- AI coding agents are allowed and expected for the build, as on the job. The answers are in your own words. In a later video call we will go through your code and your answers with you and ask you to make one small change to it live, with your usual AI coding tools, so keep your setup ready and be able to explain every part.
- Any language. Do not edit `service/tc_service.py` or `selfcheck.py`: we run our own copies.
- If you need more time or any adjustment, reply to the invitation and we'll arrange it.
