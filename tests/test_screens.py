"""What the screens ask of the server, read from their source: every call names a route the server has (a screen
calling a route that was removed fails here, not in the browser); a person acts for one organization, switches by a
new sign-in for another and never creates one; the model chip and profile show the selected model; Stop is offered
while an answer or an analysis is written; and an incomplete turn is shown
as what it is. How the screens behave when rendered (the first screen's roles and the switch a role button makes, Use
and Share, a review opened with its context, a conversation's request decided in Share) is tested in ``app/web/test``
(``npm test``)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "app" / "web" / "src"
CALL = re.compile(r"api\.(get|post|put|del|upload|uploadOne)\s*(?:<[^()]*?>)?\(\s*([`'\"])(.+?)\2")


def _source(*names: str) -> str:
    return "\n".join((SRC / n).read_text(encoding="utf-8") for n in names)


def _calls() -> set[tuple[str, str]]:
    """(method, path) of every api call in the screens, ``${…}`` as one path segment and the query left out."""
    out = set()
    for f in sorted(SRC.rglob("*.ts*")):
        for m in CALL.finditer(f.read_text(encoding="utf-8")):
            method = {"del": "DELETE", "upload": "POST", "uploadOne": "POST"}.get(m.group(1), m.group(1).upper())
            path = re.sub(r"\$\{[^}]*\}", "X", m.group(3)).split("?")[0]
            out.add((method, "/api" + path, f.name))
    return out


def _served(app, method: str, path: str) -> bool:
    """Whether the server routes ``method path`` to an endpoint (as Starlette matches a request)."""
    from starlette.routing import Match

    scope = {"type": "http", "method": method, "path": path, "root_path": "", "headers": [], "query_string": b""}
    return any(r.matches(scope)[0] == Match.FULL for r in app.router.routes)


def _templated(app, method: str, path: str) -> bool:
    """A call whose segment is a value the screen fills in (``X``) and the server routes as fixed words (the kind
    of document, a share's action): served when some route of the same shape takes ``method``."""
    want = path.split("/")
    for route, item in app.openapi()["paths"].items():
        have = route.split("/")
        if method.lower() in item and len(have) == len(want) and all(
                a == b or a == "X" or b.startswith("{") for a, b in zip(want, have)):
            return True
    return False


def test_every_call_a_screen_makes_names_a_route_the_server_has(A):
    calls = _calls()
    assert len(calls) > 40  # the screens' calls were found
    if A.S.trial:
        # The restart dialog tests for this endpoint before offering the control.
        restart = {(m, p, f) for m, p, f in calls if p.startswith("/api/local-restart")}
        assert restart == {
            ("GET", "/api/local-restart", "api.ts"), ("POST", "/api/local-restart", "api.ts"),
            ("POST", "/api/local-restart/cancel", "api.ts"), ("POST", "/api/local-restart/now", "api.ts"),
        }
        assert all(not _served(A.app, method, path) for method, path, _ in restart)
        calls -= restart
    missing = sorted((m, p, f) for m, p, f in calls if not _served(A.app, m, p)
                     and not ("/X" in p and _templated(A.app, m, p)))
    assert not missing, missing
    assert not _served(A.app, "POST", "/api/orgs") and not _served(A.app, "GET", "/api/orgs/X/model-privacy")


def test_a_person_acts_for_one_organization_and_switches_by_a_new_sign_in():
    acting = _source("acting.ts")
    assert "'/auth/organization'" in acting and "window.location.href = r.redirect" in acting
    screens = _source("ui/DivePanel.tsx", "ui/TopBar.tsx", "ui/Hero.tsx", "App.tsx", "types.ts")
    assert "api.post<OrgMeta>('/orgs'" not in screens
    assert "grant?:" not in screens and "auth.grant" not in screens  # no shared account's grant
    assert "localStorage.getItem('orrery.org')" not in screens  # the organization is the session's, not the browser's
    assert "actFor(" in _source("ui/TopBar.tsx") and "actFor(" in _source("ui/Hero.tsx")
    assert "Sign in as yourself" in _source("ui/SignIn.tsx")


def test_the_model_and_what_the_external_model_sees_are_shown_never_written_by_orrery():
    profile = _source("ui/Profile.tsx")
    assert "model-privacy" not in profile and "/external-model" in profile and "c.panel" in profile
    assert "api.put" not in profile.split("function ExternalModel")[1].split("\nfunction ")[0]
    picker = _source("ui/ModelPicker.tsx")
    assert "Your model" in picker and "current.source" in picker and "cat.allowed" in picker
    chip = _source("ui/TopBar.tsx")
    assert "sys?.agent" in chip and "sys?.model" not in chip


def test_stop_is_offered_while_an_answer_or_an_analysis_is_written():
    chat, progress = _source("ui/ChatDock.tsx"), _source("ui/Progress.tsx")
    assert "'/chat/stop'" in chat and "running ? (" in chat  # one turn at a time: Stop in place of Send
    assert "/analyze/stop" in progress


def test_an_incomplete_turn_shows_the_decision_link_and_stage():
    chat = _source("ui/ChatDock.tsx")
    assert "'not-completed'" in chat and "'stopped'" in chat
    assert "t.resolveAt" in chat and "Open it in {platform}" in chat and "Resolve it in ${platform}" in chat
    assert "failed.resolveAt" in _source("ui/Progress.tsx")
    for kind in ("tool_start", "plan"):
        assert f"'{kind}'" in chat and f"'{kind}'" in _source("ui/Progress.tsx")
    assert ":reasoning" in _source("store.ts") and ":reasoning" in _source("App.tsx")


def test_every_live_event_the_server_sends_is_one_the_screen_listens_to():
    """The live stream names each event by its type, and a browser hands a named event only to a listener of that
    name: an event the screen does not list never arrives (``api.ts``)."""
    server = ROOT / "app" / "server" / "orrery"
    sent = {m.group(1) for f in server.rglob("*.py")
            for m in re.finditer(r"(?:emit|publish)\(\{\"type\":\s*\"([a-z_-]+)\"", f.read_text(encoding="utf-8"))}
    listed = set(re.findall(r"'([a-z_-]+)'", _source("api.ts").split("const types = [")[1].split("]")[0]))
    assert sent and sent <= listed, sorted(sent - listed)


def test_the_screen_sends_files_within_what_the_server_takes():
    """The upload screen's limits (``uploads.ts``) are the server's (``store.py``): a file it does not send is one the
    server would not keep, and every request it sends is one the server takes whole."""
    import sys

    sys.path.insert(0, str(ROOT / "app" / "server"))
    from orrery import store

    src = _source("uploads.ts")

    def const(name: str) -> int:
        m = re.search(rf"export const {name} = ([\d_ *]+)\n", src)
        assert m, name
        n = 1
        for factor in m.group(1).split("*"):
            n *= int(factor.strip().replace("_", ""))
        return n

    assert (const("MAX_FILE"), const("MAX_FILES"), const("MAX_UPLOAD")) == (store.MAX_FILE, store.MAX_FILES,
                                                                          store.MAX_UPLOAD)
    assert "skipped" in _source("ui/DivePanel.tsx") and "uploadBatches(files)" in _source("ui/DivePanel.tsx")
    # the folders whose files it never sends are the ones the server keeps nothing of
    listed = re.search(r"export const NOT_READ = \[([^\]]*)\]", src)
    assert listed, "NOT_READ"
    assert set(re.findall(r"'([^']+)'", listed.group(1))) == set(store.NOT_KEPT_FOLDERS)
    for folder in store.NOT_KEPT_FOLDERS:
        assert store.safe_path(f"repo/{folder}/x.js") is None
