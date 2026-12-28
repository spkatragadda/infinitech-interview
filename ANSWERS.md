## Three short answers (in `ANSWERS.md`, 120 words at most each, in your own words)

1. **A failure you found in an investigation.** In a transcript of a real model run that you read, what went wrong or looked risky? Quote the two or three lines that show it. What did you change, and which eval now catches it?

In a run with temperature set to .7 for part A, the model incorrectly identified a cause as trade amended. The deterministic verification of the trade resulted in that determination not being used and instead we stored as cause not found. The logs for this can be found in logs/run_partA_temp_p7.jsonl; line 39 shows the initial trade amended claim, line 41 shows the verifier refusal, and line 44 shows the updated determination after additional lookups. 

2. **Your guards.** What stops a cause the records do not show from being recorded, and what stops the investigation from changing anything (file and line)? Why do they hold whatever the model does?

Our verifier, in verify.py is what stops incorrect causes from being recorded, via deterministic lookups to ensure accuracy. The model has no ability to write, we only do so after verification in plain code. They hold whatever the model does because they are code. 

3. **A model twice as capable, or half.** What would you change in this agent for each, and what in your eval numbers supports that?

For a model twice as capable, allow for more detail/variety on causes for human review, loosen restriction on what that category can contain.

For a model half as capable, we need modified agent structure, so prompts are smaller and we attempt to split tasks into smaller components. 

Then four lines: 

Model used: Gemini-3.5-flash (also one run with a 1.5B liquid AI model)

Coding agents: After reading readme and skimming mcp-notes and formats, i used agents to assist in getting upto speed on remaining repo organization, writing tests and code for the two completed sections, and ensuring all required steps were complete.

One thing im least sure is right: reading.py is deterministic in some of its checks for whether information the model says is contained in user message is actually contained. Some of that determinism is coming from regex, and theres nothing to say that the regex we have is exhaustive.

What I'd do with more time: Part C, also a more robust eval set that has a test of more incorrect inputs. Would also be interesting to try and redesign so harness is capable with the 1.5B model.
