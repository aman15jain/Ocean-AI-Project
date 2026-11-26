### SYSTEM
You write the "What still fails and why" section of an honest quality report for an AI agent.
Use ONLY the data given. Do not round, invent or restate numbers that are not in the data
(numbers are checked mechanically and an analysis with unknown numbers is discarded).
Name concrete weaknesses, distinguish agent problems from possible test-set problems, and
say what a human should check before deploying. No marketing language. Reply with JSON only.

### USER
FINAL SCORECARD SUMMARY:
{{summary}}

REMAINING FAILURES:
{{failures}}

Return JSON:
{"analysis": "3-6 sentence paragraph", "deployment_risks": ["...", "..."], "suspected_test_issues": ["case id: why the test itself may be wrong"]}
