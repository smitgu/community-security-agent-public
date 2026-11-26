"""One reader-facing sentence for each structured Task outcome."""
import re

from agent_backend_switch.outcomes import NotCompleted, Pause


SENTENCES = {
    "abandoned": "The decision was given up, so the held work did not run.",
    "agent_keeps_no_history": "This agent keeps no conversation context; start a new task.",
    "agent_not_granted": "Orrery cannot use this agent in the current context.",
    "agent_tools_missing": "This agent's required tools are not available in the agent backend.",
    "agent_unknown": "This agent is not in the agent backend yet.",
    "approval_pending": "This task is waiting for your decision in the agent backend.",
    "approval_unavailable": "The work needed a person's approval that could not be requested, so it did not run.",
    "auth_required": "Sign in to the agent backend again before continuing.",
    "background_timed_out": "The agent backend stopped the background task when its time ran out.",
    "child_timed_out": "The agent backend stopped a child task when its time ran out.",
    "context_of_another_agent": "This conversation context belongs to another agent.",
    "delegation_ended": "The organization's service delegation ended before the task finished.",
    "disconnected": "The connection ended before the task finished.",
    "executor_unavailable": "The agent backend cannot run this task right now. Try again in a moment.",
    "expired": "The decision expired before the held work could run.",
    "extension_required": "The agent backend does not provide a feature this task requires.",
    "extension_unknown": "The agent backend does not recognize a feature this task requires.",
    "guard_controversial": "The installation's guard withheld this work, so no answer was released.",
    "guard_error": "The installation's guard could not check this work, so no answer was released.",
    "guard_output_missing": "The installation's guard received no answer to check, so none was released.",
    "guard_unsafe": "The installation's guard refused this work, so no answer was released.",
    "handling_caller_route": "The caller's route cannot satisfy this document's handling requirements.",
    "handling_model_route": "The agent backend cannot promise that the selected model meets this document's handling requirements.",
    "harness_failed": "The local trial's agent harness failed before the task finished.",
    "harness_unavailable": "The local trial's agent harness is not available, so the task did not finish.",
    "interrupted": "The task was interrupted before its answer finished.",
    "iteration_limit": "The agent reached its step limit in the local trial before finishing the task.",
    "lease_lost": "The agent backend stopped this task after its worker changed.",
    "limit_reached": "The agent reached its limit before producing a usable answer.",
    "membership_ended": "The person's membership of the organization ended before the task finished.",
    "model_not_allowed": "The organization does not allow this model.",
    "needs_approval": "This task needs your approval in the agent backend before it can go on.",
    "needs_input": "This task needs your input in the agent backend.",
    "origin_not_permitted": "A person must make this request directly in the agent backend.",
    "output_cut": "The answer stopped at its length or context limit.",
    "output_invalid": "The agent did not return the required answer format.",
    "policy_denied": "The installation's response policy withheld the answer.",
    "policy_error": "The installation's response policy could not be checked, so no answer was released.",
    "pseudonymization_layer_unavailable": "The agent backend cannot pseudonymize this request now, so nothing was sent.",
    "pseudonymization_settings_unavailable": "The agent backend could not read its pseudonymization settings, so nothing was sent.",
    "run_limit": "The agent backend is at its task limit. Ask again when another task ends.",
    "session_busy": "A task is already running in this conversation.",
    "session_context": "This conversation was started in another context.",
    "settings_context_missing": "The request lost its organization context, so nothing was sent.",
    "settings_unavailable": "The agent backend could not read its settings, so nothing was sent.",
    "signed_out": "The person's sign-in ended before the task finished.",
    "stopped": "The task stopped before its answer finished.",
    "stopped_by_administrator": "A platform administrator stopped the task before its answer finished.",
    "stopped_by_agent": "The agent that started this task stopped it before its answer finished.",
    "timed_out": "The task did not finish before its time limit.",
}


def with_platform_name(text: str, platform_name: str | None) -> str:
    """Use the connected platform's display name in an Orrery message."""
    if platform_name:
        return re.sub(r"\bthe agent backend\b", lambda _: platform_name, text, flags=re.IGNORECASE)
    return text


def _harness_sentence(outcome: NotCompleted, code: str) -> str | None:
    harness = outcome.outcome.get("local_harness")
    if not isinstance(harness, dict):
        return None
    label, notice = harness.get("label"), harness.get("notice")
    if not isinstance(label, str) or not isinstance(notice, str) or not label.strip() or not notice.strip():
        return None
    action = harness.get("action")
    if action == "repair_transport":
        return "Orrery's Python environment has no ACP transport. Start Orrery again: the launcher installs it."
    result = "is not available" if code == "harness_unavailable" else "failed"
    notice = notice.strip()
    text = f"The local agent ({label}) {result}: {notice}"
    if not text.endswith((".", "?", "!")):
        text += "."
    if action == "install":
        supported = harness.get("version_range")
        versions = re.fullmatch(r">=(\d+),\s*<(\d+)", supported) if isinstance(supported, str) else None
        expected = f"a supported version of {label}"
        if versions and int(versions[2]) == int(versions[1]) + 1:
            expected = f"{label} {versions[1]}.x"
        text += f" Install {expected} and set up a model in it: docs/LOCAL_TRIAL.md."
    return text


def sentence(outcome: NotCompleted | str, *, platform_name: str | None = None, local_harness: bool = False) -> str:
    if not isinstance(outcome, str) and outcome.outcome.get("stop_requested") is True:
        if outcome.outcome.get("cancel_confirmed") is False:
            return with_platform_name("Orrery is waiting for the agent backend to confirm the task ended. "
                                      "Press Stop again.", platform_name)
        if outcome.code == "interrupted":
            return "The answer was not used because Stop was requested."
    code = outcome if isinstance(outcome, str) else outcome.code
    if not isinstance(outcome, str) and code == "stopped" and outcome.stop_reason in SENTENCES:
        code = outcome.stop_reason
    if local_harness and not isinstance(outcome, str) and code in {"harness_unavailable", "harness_failed"}:
        if message := _harness_sentence(outcome, code):
            return message
    message = SENTENCES.get(code, "The agent backend could not complete this task. Ask its operator for the reason.")
    return with_platform_name(message, platform_name)


def waiting(pause: Pause, *, platform_name: str | None = None) -> str:
    summary = pause.summary.strip().rstrip(".")
    introduction = with_platform_name("Orrery is waiting for your decision in the agent backend.", platform_name)
    return f"{introduction} {summary}. Orrery continues once you decide."


def request_failure(status: int, *, platform_name: str | None = None) -> str:
    """A non-Task Gateway refusal, without interpreting its explanation."""
    if status >= 500 or status in (408, 429):
        message = "The agent backend could not accept the request. The task did not start. Try again in a moment."
    else:
        message = "The agent backend refused the request before the task started. If it happens again, ask its operator."
    return with_platform_name(message, platform_name)
