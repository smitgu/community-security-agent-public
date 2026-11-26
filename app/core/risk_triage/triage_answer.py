"""The required answer fields and data types for a trial organization analysis."""

from itertools import islice

from jsonschema import Draft202012Validator


_OBJECTS = {"type": "array", "items": {"type": "object"}}
_STRINGS = {"type": "array", "items": {"type": "string"}}

_ANALYSIS = Draft202012Validator({
    "type": "object",
    "required": ["answer", "organization", "findings", "chokepoints", "requests"],
    "properties": {
        "answer": {"type": "string", "pattern": r"\S"},
        "organization": {
            "type": "object",
            "required": ["components"],
            "properties": {"components": {"type": "array", "items": {
                "type": "object",
                "properties": {"paths": _STRINGS, "depends_on": _OBJECTS, "controls": _OBJECTS, "unknowns": _STRINGS},
            }}},
        },
        "findings": {"type": "array", "items": {
            "type": "object",
            "properties": {"records": _STRINGS, "because": _STRINGS, "evidence": _OBJECTS, "unconfirmed": _STRINGS,
                           "importance": {"type": "number"}, "need": {"type": "number"}},
        }},
        "chokepoints": {"type": "array", "items": {
            "type": "object",
            "properties": {"exposure": {"type": "object"}, "loss_bound": {"type": "object"},
                           "impact": {"type": "number"}, "threat_records": _STRINGS},
        }},
        "requests": _OBJECTS,
    },
})


def analysis_problems(answer) -> list[str]:
    """Tell the reviewer where the answer differs from the requested form."""
    problems = []
    for error in islice(_ANALYSIS.iter_errors(answer), 12):
        field = ".".join(map(str, error.absolute_path)) or "analysis"
        if error.validator == "required":
            problems.append(f"{field}: {error.message}")
        else:
            problems.append(f"{field} does not have the type or content specified for the analysis answer")
    return problems
