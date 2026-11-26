"""An institution's screen follows the reads of its evidence as they happen: each read an audit engagement records in
its history is told to it live (``evidence-read``), so that Whom your records reach and its roles' work count it
without a reload."""
from __future__ import annotations

import shutil


def test_a_recorded_read_of_an_institutions_evidence_is_told_to_it(A, monkeypatch):
    from orrery import audit

    S = A.S
    S.orgs.ensure("reads-bank", "Reads Bank")
    seen: list[dict] = []
    monkeypatch.setattr(S, "emit", seen.append)
    try:
        r = {"id": "reads-engagement", "name": "Audit engagement"}
        by = {"sub": "sub-auditor", "name": "Ada Auditor"}
        assert audit.record_read(S, "reads-bank", r, by, "reads-auditor", now=1000.0)
        assert [e for e in seen if e.get("type") == "evidence-read"] == [
            {"type": "evidence-read", "org": "reads-bank", "relationship": "reads-engagement"}]
        assert audit.reads_of(S, "reads-bank")["reads-engagement"]["reads"] == 1
        # read again within the hour by the same person: not recorded again, so nothing is told
        assert not audit.record_read(S, "reads-bank", r, by, "reads-auditor", now=1001.0)
        assert len([e for e in seen if e.get("type") == "evidence-read"]) == 1
    finally:
        shutil.rmtree(S.orgs.root / "reads-bank", ignore_errors=True)
