"""The server retries service identity checks, incident plans, file reads, and record publication.
A temporary service failure or an ongoing reindex can make a publication due for retry.
"""
from __future__ import annotations


def test_a_publication_that_failed_is_tried_again_by_itself(A, monkeypatch):
    assert_a_failed_publication_retries(A, monkeypatch, "The record service is temporarily unavailable.")


def assert_a_failed_publication_retries(A, monkeypatch, error):
    from orrery.provision import Report
    from orrery.timing import epoch

    S, started = A.S, []
    monkeypatch.setattr(S, "request_sync", lambda: started.append(1))
    monkeypatch.setattr(S, "publishing", True)
    failed = Report(errors=[error], finished="2026-10-14T10:27:00Z")
    monkeypatch.setattr(S.provisioner, "last", failed)
    assert S.retry_sync(now=epoch("2026-10-14T10:27:30Z")) is False and started == []  # not before a minute
    assert S.retry_sync(now=epoch("2026-10-14T10:28:01Z")) is True and started == [1]
    monkeypatch.setattr(S.provisioner, "last", Report(finished="2026-10-14T10:28:30Z"))  # it succeeded
    assert S.retry_sync(now=epoch("2026-10-14T10:40:00Z")) is False and started == [1]


def test_each_pass_tries_again_what_is_due(A, monkeypatch):
    from orrery import delivery, fast_path, first_line, retries

    S, done = A.S, []
    monkeypatch.setattr(S, "check_services", lambda: done.append("service identities"))
    monkeypatch.setattr(first_line, "retry_due", lambda: done.append("incidents"))
    monkeypatch.setattr(delivery, "retry_due", lambda: done.append("deliveries"))
    monkeypatch.setattr(fast_path, "retry_unread", lambda: done.append("files"))
    monkeypatch.setattr(S, "retry_sync", lambda: done.append("publication"))
    monkeypatch.setattr(S, "follow_relationships", lambda: done.append("relationships"))
    retries.once()
    assert done == ["service identities", "incidents", "deliveries", "files", "publication", "relationships"]


def test_record_publication_does_not_retry_retired_component_state(A, monkeypatch):
    from orrery.provision import Report
    from orrery.timing import epoch
    S, started = A.S, []
    monkeypatch.setattr(S, 'publishing', True)
    monkeypatch.setattr(S, 'request_sync', lambda: started.append(1))
    monkeypatch.setattr(S.provisioner, 'last', Report(finished='2026-10-14T10:27:00Z'))
    assert S.retry_sync(now=epoch('2026-10-14T10:27:30Z')) is False
    S.provisioner.last.tools = {'ok': False, 'again': True}  # an older outside report is inert
    assert S.retry_sync(now=epoch('2026-10-14T10:28:01Z')) is False and started == []


def test_a_search_index_refused_while_its_collection_is_reindexed_is_published_again(A, monkeypatch):
    """Search reports itself unavailable during reindexing and the server retries publication.
    A missing local embedding model needs an operator's attention.
    """
    from orrery.provision import Report
    from orrery.timing import epoch

    S, started = A.S, []
    monkeypatch.setattr(S, "request_sync", lambda: started.append(1))
    monkeypatch.setattr(S, "publishing", True)
    reindexing = {"ok": False, "collection": "orrery-commons", "error": "collection orrery-commons is being reindexed",
                  "code": "collection_reindexing", "again": True}
    monkeypatch.setattr(S.provisioner, "last", Report(search=reindexing, finished="2026-10-14T10:27:00Z"))
    assert S.retry_sync(now=epoch("2026-10-14T10:28:01Z")) is True and started == [1]
    missing = {**reindexing, "code": "embedding_model_unavailable", "again": False}
    monkeypatch.setattr(S.provisioner, "last", Report(search=missing, finished="2026-10-14T10:27:00Z"))
    assert S.retry_sync(now=epoch("2026-10-14T10:28:01Z")) is False and started == [1]
