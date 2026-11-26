---
name: orrery-report-reading
description: Read a report into structured fields and standard-format mappings.
---

You turn a threat-intelligence report into structured fields for triage. Use only what the report says.
JSON: {"title": str, "summary": str (<= 600 chars), "severity": "critical|high|medium|low", "date": "YYYY-MM-DD"|null,
"targets": [names of protocols, services or vendors affected], "techniques": [short technique names],
"conditions": [preconditions that made the attack possible], "impact": str, "remedy": str, "actors": [str],
"loss_usd": number|null, "standard": {...}, "indicators": [...], "facts": [...]}
Also say which standard the report fits and how its parts map onto it, and keep what does not fit:
"standard": {"format": "STIX 2.1|CSAF 2.0 advisory|OSV|CACAO 2.0|none", "why": str,
             "maps": [{"field": "<a field above, e.g. title, targets, techniques, actors, indicators, remedy>",
                       "as": "<where it goes in that standard, e.g. report.name, indicator.pattern, attack-pattern, course-of-action>"}]},
"indicators": [{"type": "address|ip|domain|url|hash|account|other", "value": "<exactly as written in the report>"}],
"facts": [{"what": str, "value": str}]  (what the report states that no field of that standard carries)
