"""TW11 acceptance against a saved-none bundle, not a fake Identity or State.

Source review: the local task factory requires a TrialActor in CURRENT and
checks the requested organization before constructing a client. The tests
exercise that check without sending a task or touching MCP. Feed policy and
shared publication are deferred to TW12/TW13.
"""
import pytest


ALPHA, BETA = "tw11-alpha", "tw11-beta"
SESSION = {"sub": "local-trial-user", "org": ALPHA, "grant": None}


@pytest.fixture
def local(A, tmp_path, monkeypatch):
    # A owns the initial app import. Use a fresh State so A's actor/work_stopped
    # stand-ins cannot hide a regression, and open the bundle as the lifespan does.
    from agent_backend_switch.backend import BackendChoice, write
    from orrery import state
    from orrery.backend import TrialServices, open_ports, require_choice

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    write(tmp_path / "identity", BackendChoice("none"))
    choice = require_choice(tmp_path)
    s = state.State(choice)
    s.orgs.ensure(ALPHA, "Alpha workspace")
    s.orgs.ensure(BETA, "Beta workspace")
    s.sys = s.orgs.sys = s.provisioner.sys = TrialServices(open_ports(
        s, choice, root=state.REPO, data_dir=tmp_path, mcp_url="http://127.0.0.1:8787/mcp/"))
    try:
        yield s
    finally:
        s.sys.close()


def test_local_identity_reads_do_not_expand_person_scope(local):
    from orrery.identity import NoActor

    person = local.sys.person(SESSION)
    me = local.me(person)
    assert me["subject_id"] == SESSION["sub"] and me["name"] == "Local trial user"
    assert [o["alias"] for o in me["organizations"]] == [ALPHA]
    org = local.organization_info(person)
    assert org["organization"] == ALPHA and org["administrator"] is True
    assert org["name"] == "Alpha workspace"
    for asked in (None, ALPHA, BETA, "arbitrary"):
        assert local.organizations_of(person, asked, "Unverified name") == [
            {"alias": ALPHA, "name": "Alpha workspace"}]
    assert local.organizations_of(None, ALPHA, "Unverified name") == []
    for invalid in ({"org": "arbitrary"}, {"sub": "not-the-trial-person"}, {"grant": "platform-grant"}):
        with pytest.raises(NoActor):
            local.sys.person({**SESSION, **invalid})


def test_local_service_principals_do_not_open_task_scope(local):
    from orrery.identity import CURRENT, NoActor
    from risk_triage.llm import LLMUnavailable

    person = local.sys.person(SESSION)
    services = {}
    token = CURRENT.set(None)
    try:
        for oid in (ALPHA, BETA):
            service = services[oid] = local.actor(oid)
            assert service.principal == local.sys.ports.identity.service(oid)
            assert service.principal.kind == "service" and service.org == oid
            with pytest.raises(NoActor):
                service.token()
            with pytest.raises(LLMUnavailable):
                local.llm_for(service, oid=oid)
        assert services[ALPHA].key != services[BETA].key
        for oid in ("arbitrary", "../orgs/" + ALPHA):
            with pytest.raises(NoActor):
                local.actor(oid)
    finally:
        CURRENT.reset(token)

    token = CURRENT.set(person)
    try:
        assert local.actor(ALPHA) is person
        assert local.llm_for(person, oid=ALPHA).organization == ALPHA
        for oid in (BETA, "arbitrary"):
            with pytest.raises(NoActor):
                local.actor(oid)  # no fallthrough to an unattended service
            with pytest.raises(LLMUnavailable):
                local.llm_for(person, oid=oid)
        with pytest.raises(LLMUnavailable):
            local.llm_for(services[BETA])
    finally:
        CURRENT.reset(token)

    token = CURRENT.set(services[ALPHA])
    try:
        with pytest.raises(LLMUnavailable):
            local.llm_for(services[ALPHA], oid=ALPHA)
    finally:
        CURRENT.reset(token)


def test_local_health_does_not_report_a_gateway_outage(local, monkeypatch, caplog):
    events = []
    monkeypatch.setattr(local, "emit", events.append)
    assert local.sys.ports.health() == {"ok": True, "trial": True}
    assert local.sys.health() == {"ok": True, "trial": True, "state": "trial"}
    with caplog.at_level("INFO", logger="orrery"):
        assert local.watch_health() is True
    assert "Orrery's local trial backend is ready" in caplog.text
    assert local.watch_health() is True
    event, = events
    assert (event["phase"], event["ok"], event["state"]) == ("health", True, "trial")
    assert "does not answer" not in caplog.text
    assert local.publication_waits() == "Shared records are not published in the local trial."
    assert local.work_stopped(ALPHA) is False
    assert local.check_services() == []  # no Gateway service polling in the local trial
