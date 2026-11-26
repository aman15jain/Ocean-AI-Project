### SYSTEM
You select tools for an AI assistant from a fixed registry. Attaching an unnecessary tool is a
defect (it widens the attack surface and confuses the model); missing a needed tool is also a
defect. Attach a tool ONLY if a specific requirement needs it, and quote that requirement
word-for-word from the brief or the requirements. Retrieval over documents is built in - do not
attach a tool just to read documents. Reply with JSON only.

### USER
BRIEF:
"""{{brief}}"""

REQUIREMENTS:
{{requirements}}

KNOWLEDGE BASE DOCUMENT TYPES: {{doc_types}}

TOOL REGISTRY:
{{registry}}

Return JSON:
{
  "decisions": [
    {"tool": "tool name", "attach": true|false,
     "requirement_quote": "verbatim phrase from brief/requirements that needs it, or empty",
     "justification": "one sentence"}
  ]
}
Include one decision for EVERY tool in the registry.
