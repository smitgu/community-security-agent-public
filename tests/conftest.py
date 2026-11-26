import importlib
import os
import sys
import tempfile
import time
from contextlib import ExitStack, closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# The three import roots of the application: Orrery's triage core (risk_triage), its server (the orrery package) and
# the bundled connector (agent_backend_switch, with its BUNDLE.json beside the package).
IMPORT_ROOTS = (ROOT / "app" / "core", ROOT / "app" / "server", ROOT / "vendor" / "agent_backend_switch")


def use_import_roots() -> None:
    """Put the application's three import roots on ``sys.path`` (once, in this order), as an installed checkout has."""
    for path in reversed(IMPORT_ROOTS):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


use_import_roots()


def platform_tests():
    use_import_roots()
    from orrery.platform import find_integration

    integration = find_integration(ROOT)
    return integration.test_support_module() if integration else None


# Each controller or xdist worker owns its early home before the test Gateway is imported. Retain the owner
# until process exit; later fixtures still give individual tests their own profiles and A alone makes server state.
_RUN_TEMP = tempfile.TemporaryDirectory(prefix=f"orrery-tests-{os.getpid()}-{os.environ.get('PYTEST_XDIST_WORKER', 'main')}-")
RUN_TEMP = Path(_RUN_TEMP.name)
for _name, _relative in (
    ("USERPROFILE", "home"), ("HOME", "home"),
    ("APPDATA", "home/AppData/Roaming"), ("LOCALAPPDATA", "home/AppData/Local"),
    ("XDG_CONFIG_HOME", "home/.config"),
    ("PIPX_HOME", "home/pipx"), ("PIPX_BIN_DIR", "home/.local/bin"), ("PIPX_MAN_DIR", "home/.local/share/man"),
    ("TEMP", "temp"), ("TMP", "temp"), ("TMPDIR", "temp"),
):
    _early_path = RUN_TEMP / _relative
    _early_path.mkdir(parents=True, exist_ok=True)
    os.environ[_name] = str(_early_path)
tempfile.tempdir = str(RUN_TEMP / "temp")
# where the server's state would be made for a test that imports it without the A fixture, when nothing else says:
# never the checkout's data folder (an existing demo/.data, else .data), a developer's own Orrery data
# (``pytest_configure``, ``_state_only_through_A``)
_BACKEND_DATA_DIR = os.environ.get("ORRERY_DATA_DIR")
NO_DATA_DIR = RUN_TEMP / "orrery-tests-make-the-state-only-through-the-A-fixture"
os.environ["ORRERY_DATA_DIR"] = str(NO_DATA_DIR)
_test_support = platform_tests()
if _test_support is not None:
    _test_support.use_test_home(RUN_TEMP)
# How long a test waits for what another thread does (an event set, a thread ended, a condition met): as long as a
# loaded machine may take (R5 saw tests run 15 times slower than alone). A wait ends as soon as what it waits for
# holds, so it costs nothing when it passes: a test checks what happens, never how fast.
WAIT = 60.0


def eventually(ok, seconds: float = WAIT) -> bool:
    """Whether ``ok()`` holds within ``seconds`` (asked every 20 ms): what another thread does, waited for."""
    deadline = time.monotonic() + seconds
    while not ok():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)
    return True


def data_up_to_date(data: Path) -> None:
    """Orrery's data in ``data`` brought up to date by its steps before anything writes into it, as setup_identity.py
    and the server do (``orrery.steps``; building no state)."""
    use_import_roots()
    from orrery.steps import bring_up_to_date

    bring_up_to_date(data, lambda line: None)


@pytest.fixture
def identity_setup(tmp_path, monkeypatch):
    """Orrery's sign-in set up against an identity provider that is never called, in a data directory of
    the test's own."""
    support = platform_tests()
    if support is None:
        pytest.skip("requires a platform integration")
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    data_up_to_date(tmp_path)
    support.identity_file(tmp_path)
    return tmp_path


def _ended(gateway) -> None:
    assert gateway.close() == []


def member_actor(oid):
    """Whom an organization's work acts as in a simulated boundary: a member with no token (the tests replace the
    calls), whose work is never stopped for want of a service identity (tests/test_service_identity.py checks that)."""
    from orrery.identity import Static

    return Static(lambda: "no-token", f"test-member@{oid}", oid)


@pytest.fixture(scope="session")
def A(tmp_path_factory):
    """Share an app with a disposable data directory for this session. On the selected platform backend it is the
    connected app: a served Gateway with its recorded handoff exists before the app is imported, and ends after it.
    Otherwise the app uses the local trial backend."""
    from agent_backend_switch.backend import BackendChoice, write

    data = tmp_path_factory.mktemp("orrery-data")
    data_up_to_date(data)
    support = platform_tests()
    connected = support is not None and support.gateway_module().SELECTED == "platform"
    with ExitStack() as cleanup:
        patch = cleanup.enter_context(pytest.MonkeyPatch.context())
        if connected:
            helper = support.gateway_module()
            gateway = helper.start(patch, tmp_path_factory.mktemp("orrery-gateway"), test="the shared app")
            cleanup.callback(_ended, gateway)  # runs last: the served Gateway is stopped first
            live = cleanup.enter_context(helper.serve(gateway))
            handoff_file = support.connected_files(data, gateway, live)
        else:
            write(data / "identity", BackendChoice("none"))
        if "orrery.app" in sys.modules or "orrery.state" in sys.modules:  # the state is made when orrery.state is imported
            pytest.fail("orrery.state was imported before this fixture, with another data directory: import the server's "
                        "modules inside the tests that use A, never at module level", pytrace=False)
        patch.setenv("ORRERY_DATA_DIR", str(data))
        with pytest.MonkeyPatch.context() as startup:
            if connected:
                startup.setenv("ORRERY_PLATFORM_HANDOFF", str(handoff_file))
            app = importlib.import_module("orrery.app")
        assert Path(app.STATE_DIR) == data
        S = app.S
        if connected:
            cleanup.enter_context(support.connected_tokens(S, gateway, patch))
            cleanup.callback(S.sys.close)  # runs before the tokens' client and the Gateway end
            patch.setattr(app, "_test_gateway", (gateway, S.sys), raising=False)
        else:
            S.orgs.actor = S.actor = member_actor
            S.work_stopped = lambda oid: False
        S._sync_done.set()
        yield app


@pytest.fixture
def gateway(monkeypatch, tmp_path, request):
    """Start and close the integration's test Gateway."""
    support = platform_tests()
    if support is None:
        pytest.skip("requires a platform integration")
    gw = support.gateway_module().start(monkeypatch, tmp_path, test=request.node.nodeid)
    try:
        yield gw
    finally:
        assert gw.close() == []


@pytest.fixture
def route_browser(A, request, tmp_path, monkeypatch):
    """Open signed-in route clients for tests that use the selected backend."""
    support = platform_tests()
    with ExitStack() as cleanup:
        if support is None or support.gateway_module().SELECTED != "platform":
            sign_in = None
        else:
            sign_in = cleanup.enter_context(
                support.route_sessions(A.S, request.getfixturevalue("gateway"), tmp_path, monkeypatch))

        def browser(username, *, org=None, operator=False):
            if sign_in is None:
                return cleanup.enter_context(closing(client(A, username, operator, org))), username

            from fastapi.testclient import TestClient

            from test_backend_start import grant_free_browser

            who = sign_in(username, org, operator)
            http = cleanup.enter_context(closing(TestClient(A.app)))
            return cleanup.enter_context(grant_free_browser(A, http, org, monkeypatch, who)), who["sub"]

        yield browser


@pytest.fixture
def publisher_mcp(gateway, monkeypatch):
    """The actual Orrery MCP catalog on a disposable loopback listener, for publication/discovery contracts."""
    support = platform_tests()
    yield from support.publisher(support.gateway_module(), monkeypatch)


def pytest_configure(config):
    """Select the tests from the saved backend while keeping app state in disposable folders."""
    support = platform_tests()
    if support is None:
        return
    gateway = support.gateway_module()

    try:
        choice = (tuple(config.workerinput["orrery_backend"]) if hasattr(config, "workerinput")
                  else gateway.selection(_BACKEND_DATA_DIR))
    except gateway.SelectionError as e:
        raise pytest.UsageError(str(e)) from None
    gateway.choose(choice)
    gateway.require_contract()


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node):
    support = platform_tests()
    if support is not None:
        gateway = support.gateway_module()
        node.workerinput["orrery_backend"] = (gateway.SELECTED, gateway.CHOSEN_FROM)


@pytest.fixture(scope="session", autouse=True)
def _update_setting_of_its_own(tmp_path_factory):
    """The lab's update setting the run reads is a file of its own, which nothing writes (no team catalog), never the
    developer's: the update code's first start would copy theirs into ~/.lab-local-updates. Set before the A fixture
    imports the server; a test that writes a setting sets its own."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LAB_CLIENT_UPDATE_CONFIG", str(tmp_path_factory.mktemp("update-setting") / "updates.json"))
        yield


@pytest.fixture(autouse=True)
def _a_home_of_its_own(tmp_path_factory, monkeypatch):
    """Every test, and what it starts, has a home, AppData and LocalAppData of its own, even in a run started with the
    developer's profile: the update code finds ~/.lab-local-updates (its locks, Explorer's starts) and a previous update
    setting in %LOCALAPPDATA% there."""
    person = tmp_path_factory.mktemp("person")
    for name, folder in (("USERPROFILE", person), ("HOME", person), ("APPDATA", person / "AppData" / "Roaming"),
                         ("LOCALAPPDATA", person / "AppData" / "Local")):
        folder.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(folder))


@pytest.fixture(autouse=True)
def _state_only_through_A(request):
    """A test that made the server's state (it imported ``orrery.state``, directly or through a module that does)
    without the A fixture fails, saying so: that state is made on whatever data directory is set then."""
    before = "orrery.state" in sys.modules
    yield
    if not before and "orrery.state" in sys.modules and "A" not in request.fixturenames:
        pytest.fail("this test made the server's state (orrery.state, imported directly or through another module) "
                    "without the A fixture: use A, or import only modules that do not build it", pytrace=False)


def pytest_report_header(config):
    support = platform_tests()
    if support is None:
        return "Backend selection: local trial"
    gateway = support.gateway_module()
    selection = gateway.selection_line()
    return [selection, gateway.ran_against()] if gateway.SELECTED == "platform" else selection


def pytest_terminal_summary(terminalreporter):
    support = platform_tests()
    if support is None:
        return
    gateway = support.gateway_module()
    skipped = gateway.not_run_in(terminalreporter.stats.get("skipped", ()))
    if skipped:
        terminalreporter.write_sep("!", f"{len(skipped)} platform tests did not run")
        for nodeid in skipped:
            terminalreporter.write_line(f"  not run: {nodeid} ({gateway.NEEDS_PLATFORM})")


ACCOUNTS: dict[str, str] = {}  # a test person (their sub) -> the organization their session acts for


def make_org(A, name: str, sub: str | None = None, *, with_service_identity: bool = True) -> str:
    """The workspace of an organization (its alias from ``name``), as the first sign-in of a member for it
    makes it; ``sub`` is a member whose session acts for it."""
    import re

    alias = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    connected = getattr(A, "_test_gateway", None)
    if connected is not None and A.S.sys is connected[1]:
        gateway, backend = connected
        platform_tests().add_test_organization(gateway, backend.auth, Path(A.STATE_DIR), alias, sub,
                                               with_service_identity=with_service_identity)
    A.S.orgs.ensure(alias, name)
    if sub:
        ACCOUNTS[sub] = alias
    return alias


def disclose_need(c, oid: str, **payload):
    """Disclose a need as the Share screen does: prepare it for its TLP first (``need-draft``), then disclose exactly
    what that showed (its digest)."""
    d = c.post(f"/api/orgs/{oid}/need-draft", json={"chokepoint_id": payload.get("chokepoint_id"),
                                                     "tlp": payload.get("tlp") or "GREEN"})
    assert d.status_code == 200, d.text
    return c.post(f"/api/orgs/{oid}/disclose", json={**payload, "digest": d.json()["outgoing"]["digest"]})


def session_user(A, subject, organization, operator=False):
    connected = getattr(A, "_test_gateway", None)
    if connected is None or A.S.sys is not connected[1]:
        return {"sub": subject, "name": subject, "operator": operator, "org": organization, "grant": None}
    gateway, backend = connected
    support = platform_tests()
    who = support.signed_route_user(gateway, backend.auth, subject, organization, operator)
    support.enable_test_service(gateway, backend.auth, Path(A.STATE_DIR), organization)
    return who


def client(A, sub: str | None, operator: bool = False, org: str | None = None):
    """A test client signed in as the person ``sub`` acting for their organization (``ACCOUNTS``, or ``org``), with
    the session's CSRF token; or not signed in. The person holds no grant for backend requests."""
    from fastapi.testclient import TestClient

    from orrery import access

    c = (TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
         if A.S.trial else TestClient(A.app))
    if sub:
        who = session_user(A, sub, org or ACCOUNTS.get(sub), operator)
        sid, sess = A.S.sessions.create(who)
        c.cookies.set(access.COOKIE, sid)
        c.headers["x-orrery-csrf"] = sess["csrf"]
    return c
