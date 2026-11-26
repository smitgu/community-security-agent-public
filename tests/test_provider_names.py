"""Whose answers count for a need is said by name: a provider on the trusted verifier list whose directory entry is not
published (its profile names nothing yet) is named by its organization, never by its id."""
from __future__ import annotations

import shutil


def test_a_trusted_provider_without_a_directory_entry_is_named_by_its_organization(A):
    from orrery.member_agent import provider_name

    S = A.S
    S.orgs.ensure("names-org", "Names Org")
    try:
        assert provider_name({"org-kairos": "Kairos Pay"}, "org-kairos") == "Kairos Pay"
        assert provider_name({}, "org-names-org") == "Names Org"
        assert provider_name({}, "org-nowhere") == "org-nowhere"  # nothing to name it by: said as it is
    finally:
        shutil.rmtree(S.orgs.root / "names-org", ignore_errors=True)
