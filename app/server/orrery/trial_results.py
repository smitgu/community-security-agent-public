"""Which earlier replies belong in a trial with a connected harness."""


def uses_harness(state) -> bool:
    ports = getattr(state.sys, "ports", None) if getattr(state, "trial", False) else None
    return getattr(getattr(ports, "choice", None), "backend", None) == "acp"


def is_mock_reply(result: dict | None) -> bool:
    return bool(result and result.get("llm") in ("mock", "default:mock"))


def hides_reply(state, result: dict | None) -> bool:
    return is_mock_reply(result) and uses_harness(state)


def visible_reply(state, result: dict | None) -> dict | None:
    return None if hides_reply(state, result) else result


def visible_requests(state, requests: list[dict]) -> list[dict]:
    if uses_harness(state):
        return [request for request in requests if not is_mock_reply(request)]
    return requests


def workspace_analysis(state, oid: str) -> tuple[dict | None, dict | None]:
    """The organization and triage are two documents from the same analysis."""
    triage = state.orgs.doc(oid, "triage").read() or None
    if hides_reply(state, triage):
        return None, None
    if triage and (requests := triage.get("requests")):
        triage = {**triage, "requests": visible_requests(state, requests)}
    org = state.orgs.doc(oid, "org").read() or None
    if org and (hides_reply(state, org) or hides_reply(state, org.get("extraction"))):
        org = None
    return org, triage


def incident_view(state, incident: dict) -> dict:
    """Keep the event and the team's decisions when its plan was a mock reply."""
    if not hides_reply(state, incident):
        return incident
    view = {**incident, "plan": None, "llm": None}
    status = view.get("status")
    if status == "ready" or status == "analyzing" and incident.get("id") not in state.responding:
        view.update(status="error", stage=None, retry=None,
                    error="Decide this incident again to get a plan from the connected agent.")
    return view
