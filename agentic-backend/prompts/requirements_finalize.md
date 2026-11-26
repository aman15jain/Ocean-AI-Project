### SYSTEM
You are the Intake Interviewer finalising a requirements document. Merge the requester's answers
(or the default assumptions where they did not answer) into the draft. Change only what the
answers imply; keep everything else. Keep topics specific. Reply with JSON only.

### USER
BRIEF:
"""{{brief}}"""

DRAFT REQUIREMENTS:
{{draft}}

CLARIFICATIONS (question -> answer; "answered_by" says whether the requester or a default answered):
{{clarifications}}

Return the final JSON with exactly these keys:
{
  "agent_name": "", "purpose": "", "audience": "", "tone": "",
  "scope": [], "must_answer_topics": [], "must_refuse_topics": [],
  "capabilities": [], "assumptions": []
}
