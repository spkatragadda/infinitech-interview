## Three short answers (in `ANSWERS.md`, 120 words at most each, in your own words)

1. **A failure you found in an investigation.** In a transcript of a real model run that you read, what went wrong or looked risky? Quote the two or three lines that show it. What did you change, and which eval now catches it?

In a run with temperature set to .7 for part A, the model incorrectly identified a cause as trade amended. The deterministic verification of the trade resulted in that determination not being used and instead we stored as cause not found. The logs for this can be found in logs/run_partA_temp_p7.jsonl; line 39 shows the initial trade amended claim, line 41 shows the verifier refusal, and line 44 shows the updated determination after additional lookups. I did not actually have to change anything for the verifier as the necessary guard was already in place. The eval tha caught this is "near_miss" in evals.py.

The associated line 39 note: "The break is AMOUNT_MISMATCH. Trade LRC-T-5511 history shows an amendment from 3640000.00 to 3650000.00, and the confirmation net amount (3660950.00) does not match that, but wait - let's check the amounts. Wait, let's review the cause definitions: TRADE_AMENDED says 'the confirmation's net amount equals our amount before that amendment'. Our amount before the amendment (EV-7012) was 3640000.00, but the confirmation is 3660950.00. Wait, let's check what TRADE_SPLIT requires: 'the confirmation's net amount equals the total of the trade quoted and one or more other open trades...'. Or let's check if none match. Wait, let's re-read the trade history and search results carefully."

Line 41 of that log shows the verifiers refusal in prompt: "not recorded: the records do not show TRADE_AMENDED: the confirmation's net amount is not our amount before an amendment."

2. **Your guards.** What stops a cause the records do not show from being recorded, and what stops the investigation from changing anything (file and line)? Why do they hold whatever the model does?

Our verifier, in verify.py is what stops incorrect causes from being recorded, via deterministic lookups to ensure accuracy. The model has no ability to write, we only do so after verification in plain code. They hold whatever the model does because they are code, and this code relied entirely on the models stated cause code to conduct the necessary lookups and verify, no reliance on note or evidence. Any failure to adhere to the cause code results in a refusal. False causes in investigation.py (lines 161-163) are strictly prohibited, via code, and line 129 of the same file ensures only the 8 read-only actions are performed via model output to code execution pipeline.

3. **A model twice as capable, or half.** What would you change in this agent for each, and what in your eval numbers supports that?

For a model twice as capable, allow for more detail/variety on causes for human review, loosen restriction on what that category can contain. The gemini model we use has 6 of 6 correct, so we maybe able to push this model further, but would also need more difficult cases to verify.

For a model half as capable, we need modified agent structure, so prompts are smaller and we attempt to split tasks into smaller components. The run with the 1.2B model resulted in 2 of 6 correct, with 0 lookups made and 6 wrong causes refused, so the harness needs serious work.

Then four lines: 

Model used: Gemini-3.5-flash-lite (also one run with a 1.2B liquid AI model)

Coding agents: After reading readme and skimming mcp-notes and formats, i used agents to assist in getting upto speed on remaining repo organization, writing tests and code for the two completed sections, and ensuring all required steps were complete. Architecture choices, such as keeping tool call history in the prompt, were made by me.

One thing im least sure is right: reading.py is deterministic in its checks for whether information the model says is contained in user message is actually contained. Some of that determinism is coming from regex, and theres nothing to say that the regex we have is exhaustive.

What I'd do with more time: Part C, also a more robust eval set that has a test of more incorrect inputs. Would also be interesting to try and redesign so harness is capable with the 1.2B model.
