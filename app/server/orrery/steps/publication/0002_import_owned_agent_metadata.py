"""Drop retired publisher bookkeeping without changing resources, ownership or other metadata."""


def upgrade(manifest):
    manifest.pop("skills", None)
    manifest.pop("tools", None)
