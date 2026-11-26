"""Translate public ACP session updates into one task's ordered progress."""
from ...outcomes import Progress
from .permissions import display_tool_name


def _wire(value):
    return value.model_dump(by_alias=True) if hasattr(value, "model_dump") else value

class Events:
    def __init__(self, profile, definition, app_name, on_progress=None):
        self.profile, self.definition, self.app_name = profile, definition, app_name
        self._on_progress = on_progress or (lambda event: None)
        self._maximum = definition.get("limits", {}).get("max_iterations")
        if type(self._maximum) is not int or self._maximum < 1:
            raise ValueError("The agent needs a positive max_iterations limit.")
        self._seq = 0
        self.tool_calls = 0
        self.exceeded = False
        self.begin_prompt()

    def begin_prompt(self):
        self.answer = ""
        self._calls = {}
        self._started = set()

    def _emit(self, kind, **values):
        self._seq += 1
        self._on_progress(Progress(seq=self._seq, kind=kind, **values))

    def notice(self, text):
        self._emit("notice", text=text)

    def update(self, update) -> bool:
        event = _wire(update)
        if "update" in event:
            event = _wire(event["update"])
        kind = event.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = _wire(event.get("content", {}))
            if content.get("type") == "text" and isinstance(content.get("text"), str):
                self.answer += content["text"]
                self._emit("text", text=content["text"])
        elif kind == "plan":
            entries = [_wire(entry) for entry in event.get("entries", ())]
            text = "\n".join(f"{entry.get('status', 'pending')}: {entry.get('content', '')}" for entry in entries)
            self._emit("plan", text=text, output=entries)
        elif kind in {"tool_call", "tool_call_update"}:
            event = {key: value for key, value in event.items() if value is not None}
            call_id = event.get("toolCallId")
            if not isinstance(call_id, str):
                return False
            call = self._calls.setdefault(call_id, {})
            for key in ("name", "title", "rawInput", "rawOutput", "status"):
                if key in event:
                    call[key] = event[key]
            if "rawOutput" not in event and "content" in event:
                call["rawOutput"] = event["content"]
            first_excess = False
            if kind == "tool_call" and call_id not in self._started:
                self._started.add(call_id)
                self.tool_calls += 1
                if self.tool_calls > self._maximum and not self.exceeded:
                    self.exceeded = first_excess = True
            name = call.get("name") or call.get("title") or "tool"
            shown = display_tool_name(name, self.profile, self.definition, self.app_name)
            status = call.get("status")
            self._emit("tool", tool=shown, text=call.get("title"), input=call.get("rawInput"),
                       output=call.get("rawOutput"), ok=True if status == "completed" else False if status == "failed" else None)
            return first_excess
        return False
