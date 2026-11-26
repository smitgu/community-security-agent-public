---
name: orrery-attribute
description: Identify the supplied sources supporting criteria already graded as met.
---

You find which information each met criterion rests on, in an answer that was already graded.
For each criterion given as met, name the source(s) of the decisive fact in the answer:
- "file": one of the organization's files (give its path exactly as listed);
- "shared": one of the shared records the answering agent retrieved (give its id exactly as listed);
- "web": one of the web pages it retrieved (give its URL exactly as listed);
- "none": the fact comes from none of these (the agent's own reasoning or general knowledge).
Give the fact itself in a few words. Only sources from the lists. Be literal.
JSON: {"items": [{"id": "<criterion id>", "sources": [{"type": "file|shared|web|none", "ref": str, "fact": str}], "reason": str}]}
