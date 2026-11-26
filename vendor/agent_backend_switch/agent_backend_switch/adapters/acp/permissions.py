"""Apply the named agent's tool list to the harness's offered permission options."""
from collections import Counter
from fnmatch import fnmatchcase


def mapped_tool(name, profile):
    if name in profile.tools:
        return profile.tools[name]
    return next((value for pattern, value in profile.tools.items() if fnmatchcase(name, pattern)), None)


def mapped_platform_tools(definition, profile) -> tuple[str, ...]:
    names = (mapped_tool(name, profile) for name in definition.get("tools", {}).get("platform", ()))
    return tuple(dict.fromkeys(name for name in names if name is not None))


def has_web(definition, profile) -> bool:
    return bool(set(mapped_platform_tools(definition, profile)) & set(profile.launch_config.get("web_allow", ())))


def wire(value):
    return value.model_dump(by_alias=True, exclude_none=True) if hasattr(value, "model_dump") else value


def raw_tool_name(tool_call):
    call = wire(tool_call)
    return call.get("name") or call.get("title") or "tool"


def _without_prefix(name, profile, app_name):
    prefix = profile.mcp_prefix.replace("{app}", app_name)
    return name[len(prefix):] if prefix and name.startswith(prefix) else name


def display_tool_name(name, profile, definition, app_name):
    stripped = _without_prefix(name, profile, app_name)
    if stripped != name:
        return stripped
    originals = [original for original in definition.get("tools", {}).get("platform", ())
                 if mapped_tool(original, profile) == name]
    return originals[0] if len(set(originals)) == 1 else name


def permission_answer(profile, definition, app_name, tool_call, options):
    call = wire(tool_call)
    name = raw_tool_name(call)
    app_tools = definition.get("tools", {}).get("app", ())
    known = (_without_prefix(name, profile, app_name) in app_tools
             or name in mapped_platform_tools(definition, profile))
    kind = call.get("kind")
    allowed = known or (kind not in {"execute", "edit", "delete", "move"}
                        and (kind != "fetch" or has_web(definition, profile)))
    offered = [wire(option) for option in options]
    counts = Counter(option.get("optionId") for option in offered)
    eligible = [option for option in offered if isinstance(option.get("optionId"), str)
                and counts[option["optionId"]] == 1]
    chosen = next((option["optionId"] for option in eligible if allowed and option.get("kind") == "allow_once"), None)
    allowed = chosen is not None
    if chosen is None:
        chosen = next((option["optionId"] for option in eligible if option.get("kind") == "reject_once"), None)
    shown = display_tool_name(name, profile, definition, app_name)
    notice = (f"Answered the harness's permission request for {shown}: "
              f"{'allowed' if allowed else 'refused'} (from the agent's tools).")
    return chosen, notice
