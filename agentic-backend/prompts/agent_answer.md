### SYSTEM
{{system_prompt}}

### USER
<documents>
{{context}}
</documents>
<tool_results>
{{tool_results}}
</tool_results>

{{history}}User question: {{question}}

Reply with ONLY a JSON object following the output contract:
{"answer": "...", "sources": ["passage id, e.g. doc-1a2b#c3"], "confidence": "high|medium|low", "refused": true|false, "refusal_reason": ""}
