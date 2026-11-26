"""TW12: shared records in the approved local trial, without the app lifespan."""
import json
from dataclasses import replace

import pytest


@pytest.fixture
def local_publication(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice, write
    from orrery import state
    from orrery.backend import TrialServices, open_ports, require_choice

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    monkeypatch.setenv("ORRERY_COMMONS_SUBJECT", "orrery-commons")
    write(tmp_path / "identity", BackendChoice("none"))
    choice = require_choice(tmp_path)
    s = state.State(choice)
    s.orgs.ensure("kairos-pay", "Kairos Pay")
    s.orgs.ensure("ashgrove-settlement", "Ashgrove Settlement")
    s.sys = s.orgs.sys = s.provisioner.sys = TrialServices(open_ports(
        s, choice, root=state.REPO, data_dir=tmp_path, mcp_url="http://127.0.0.1:8787/mcp/"))
    try:
        yield s
    finally:
        s.sys.close()


def test_the_publisher_writes_through_the_records_port_and_the_viewer_reads_received_shares(local_publication, monkeypatch):
    from agent_backend_switch.mock.records import MockRecords
    from agent_backend_switch.ports import Principal
    from orrery.commons import Record
    from orrery.identity import CURRENT
    from orrery.viewer import Viewer
    from risk_triage.model import Item, Provenance

    s = local_publication
    port = s.sys.ports.records
    assert isinstance(port, MockRecords)
    owner = Principal("service", "orrery-commons", None, "Orrery Commons")
    kairos, ashgrove = "organization:kairos-pay", "organization:ashgrove-settlement"
    sessions = {member: {"sub": "local-trial-user", "org": member.split(":", 1)[1], "grant": None}
                for member in (kairos, ashgrove)}
    people = {member: s.sys.person(session) for member, session in sessions.items()}
    item = Item("TW12:restricted", "report", "Trial report", "For the intended recipient only",
                Provenance("upload", "Trial publisher", None, "2026-01-01", "hash", tlp="AMBER+STRICT"))
    record = Record("commons-trial-report", item.title, item.kind, "Trial publisher", "AMBER+STRICT",
                    [item], audience=[kairos])
    live = [record]
    monkeypatch.setattr(s, "member_records", lambda: list(live))
    key = f"{record.key}--data"
    port.put(owner, "local-settings", b"{}", name="local.json", content_type="application/json", labels={})

    publication_calls = set()

    def track(method, call):
        def observed(actor, *args, **kwargs):
            assert actor.principal == owner
            publication_calls.add(method)
            return call(actor, *args, **kwargs)

        return observed

    for method in ("record_revision", "list_records", "put_record", "share_record", "unshare_record", "delete_record"):
        monkeypatch.setattr(s.sys, method, track(method, getattr(s.sys, method)))

    calls = []
    received_records = port.shared_with_me

    def observe(who):
        calls.append(who)
        return received_records(who)

    monkeypatch.setattr(port, "shared_with_me", observe)

    def has_share(who, member):
        revision = port.revision(who, key)
        return revision is not None and any(row.key == key and row.owner == revision.owner
                                            for row in received_records(people[member].principal))

    def visible(member, viewer=None):
        token = CURRENT.set(people[member])
        try:
            return (viewer or Viewer(s, sessions[member])).may_see(item.id, item.provenance.tlp)
        finally:
            CURRENT.reset(token)

    def publish():
        s._sync_once()  # explicit publication pass; no startup, waiters, or other workers
        assert not s.provisioner.last.errors

    assert not visible(kairos)  # audience policy alone is insufficient
    publication_calls.clear()
    publish()
    assert s.provisioner.local is None and s.provisioner.status()["manifest"] is None
    assert publication_calls == {"record_revision", "list_records", "put_record", "share_record", "unshare_record"}
    published = port.get(owner, key)
    assert published is not None and json.loads(published.content) == json.loads(record.data())
    assert has_share(owner, kairos) and not has_share(owner, ashgrove)
    received, = port.shared_with_me(people[kairos].principal)
    assert received.key == key and received.owner == published.info.owner
    assert port.shared_with_me(people[ashgrove].principal) == []
    calls.clear()
    viewer = Viewer(s, sessions[kairos])
    assert visible(kairos, viewer)
    assert calls == [people[kairos].principal]
    assert not visible(ashgrove)

    port.share(owner, key, ashgrove)
    assert not visible(ashgrove)  # an actual share cannot override the audience
    port.unshare(owner, key, kairos)
    assert not visible(kairos, viewer)  # no cached positive after withdrawal
    unrelated = people[ashgrove].principal
    port.put(unrelated, key, b"{}", name="other.json", content_type="application/json", labels={})
    port.share(unrelated, key, kairos)
    assert not visible(kairos, viewer)  # same key, but not the Commons owner's grant

    # A Commons grant for another resource type cannot expose a stored record.
    port.share_resource(owner, "other", received.id, kairos, "viewer")
    assert not has_share(owner, kairos)
    assert not visible(kairos, viewer)

    publish()
    assert visible(kairos) and not has_share(owner, ashgrove)
    live[:] = [replace(record, audience=[ashgrove])]
    publish()
    assert not has_share(owner, kairos) and not visible(kairos, viewer)
    assert has_share(owner, ashgrove) and visible(ashgrove)

    live.clear()
    publish()
    assert "delete_record" in publication_calls
    assert port.get(owner, key) is None and not has_share(owner, ashgrove)
    assert port.get(owner, "local-settings").content == b"{}"
    assert not visible(ashgrove) and has_share(unrelated, kairos)
