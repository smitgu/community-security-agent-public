"""Construct one harness prompt from the app's actual ordered skills and task."""
import json

from .permissions import mapped_tool

JSON_REPAIR = "Your answer was not one JSON object. Return exactly one JSON object and nothing else."


def build_prompt(definition, skills, *, text, data, profile, app_name):
    ordered = []
    for name in definition.get("instructions", {}).get("skills", ()):
        if name not in skills:
            raise ValueError(f"The agent skill {name!r} is not available.")
        ordered.append(skills[name])
    prompt = "Instructions:\n" + "\n\n".join(ordered) + "\n\nTask:\n" + text
    if data is not None:
        prompt += "\n\nData (JSON):\n```json\n" + json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n```"
    removed = [name for name in definition.get("tools", {}).get("platform", ()) if mapped_tool(name, profile) is None]
    if removed:
        prompt += "\n\nNot available here:\n" + ", ".join(removed) + "."
    if definition.get("output", {}).get("media_type") == "application/json":
        prompt += "\n\nReturn exactly one JSON object and nothing else."
    return prompt
