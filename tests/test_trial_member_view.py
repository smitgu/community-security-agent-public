"""AT-TW12: the member reads the local Records and Knowledge ports without app startup."""
import json
from dataclasses import replace

import pytest


def test_trial_member_view_reads_only_current_commons_shares(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice, write
    from agent_backend_switch.mock.knowledge import REASON, MockKnowledge
    from agent_backend_switch.mock.records import MockRecords
    from agent_backend_switch.ports import NotAvailable, Principal
    from orrery import state
    from orrery.backend import TrialServices, open_ports, require_choice
    from orrery.commons import Record
    from orrery.identity import CURRENT
    from risk_triage.model import Item, Provenance

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    monkeypatch.setenv("ORRERY_COMMONS_SUBJECT", "trial-view-commons")
    write(tmp_path / "identity", BackendChoice("none"))
    choice = require_choice(tmp_path)
    s = state.State(choice)
    recipient, other = "organization:trial-view-alpha", "organization:trial-view-beta"
    for member in (recipient, other):
        s.orgs.ensure(member.split(":", 1)[1])
    s.sys = s.orgs.sys = s.provisioner.sys = TrialServices(open_ports(
        s, choice, root=state.REPO, data_dir=tmp_path, mcp_url="http://127.0.0.1:8787/mcp/"))
    try:
        port = s.sys.ports.records
        assert isinstance(port, MockRecords) and isinstance(s.sys.ports.knowledge, MockKnowledge)
        owner = Principal("service", "trial-view-commons", None, "Orrery Commons")
        unrelated = s.actor_for(other).principal
        person = s.sys.person({"sub": "local-trial-user", "org": "trial-view-alpha", "grant": None})
        item = Item("TW12:view", "report", "Trial report", "The shared structured item",
                    Provenance("upload", "Publisher", None, "2026-01-01", "hash", tlp="GREEN"))
        record = Record("trial-report", item.title, item.kind, "Publisher", "GREEN", [item])
        key = f"{record.key}--data"

        def share(who, key, data):
            answer = port.put(who, key, data, name=key, content_type="application/json", labels={})
            port.share(who, key, recipient)
            return answer.etag

        def view():
            token = CURRENT.set(person)
            try:
                return s.view(recipient)
            finally:
                CURRENT.reset(token)

        share(owner, key, record.data())
        share(unrelated, key, record.data())
        assert port.get(unrelated, key).info.sha256 == port.get(owner, key).info.sha256
        share(owner, "bad-json--data", b"{")
        wrong_format = json.loads(replace(record, key="wrong-format").data()) | {"format": "other/1"}
        share(owner, "wrong-format--data", json.dumps(wrong_format).encode())
        share(owner, "not-structured", replace(record, key="not-structured").data())
        racing = replace(record, key="racing")
        share(owner, "racing--data", racing.data())
        share(owner, "withdrawn--data", replace(record, key="withdrawn").data())
        ids = {row.key: row.id for row in port.shared_with_me(person.principal)}
        read, revision = port.shared_record, port.revision
        checked = set()

        def check_publisher(who, key):
            assert who == owner
            checked.add(key)
            return revision(who, key)

        def read_during_update(who, record_id):
            assert who == person.principal
            if record_id == ids["racing--data"]:
                share(owner, "racing--data", replace(racing, title="New version").data())
            elif record_id == ids["withdrawn--data"]:
                port.unshare(owner, "withdrawn--data", recipient)
            return read(who, record_id)

        monkeypatch.setattr(port, "revision", check_publisher)
        monkeypatch.setattr(port, "shared_record", read_during_update)
        loaded = view()
        assert key in checked
        assert loaded.loaded_at > 0
        assert loaded.items == {item.id: item}
        assert loaded.item_record == {item.id: record.key}
        assert list(loaded.records) == [record.key]
        assert s.view(other).records == {}
        for call, arg in ((loaded.search, "report"), (loaded.related, item.id)):
            with pytest.raises(NotAvailable) as error:
                call(arg)
            assert (error.value.port, str(error.value)) == ("knowledge", REASON)

        port.unshare(owner, key, recipient)
        port.unshare(owner, "racing--data", recipient)
        assert view().records == {}  # the identical unrelated share remains, but must not substitute
    finally:
        s.sys.close()
