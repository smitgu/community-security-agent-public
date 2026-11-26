"""orgs/: a sharing draft may wait for the platform (shares.json: an item with "status": "waiting", "waiting": why, and
"draft": null), drafted once it answers, where before it was not kept at all. A draft stored before never waits, so the
data stored before is in this shape already and nothing changes; the step records that an Orrery from before it, which
would not know a waiting draft, is not to read this data."""

REPLACES = {"name": "drafts_wait_for_\u0073ysterrae",
            "checksum": "23d289c84c6c08da510e356ec0557e31571277b519d78bf7a3c3dfa68e2764b9"}

def upgrade(place):
    pass
