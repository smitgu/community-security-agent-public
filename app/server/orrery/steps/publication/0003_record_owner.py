"""Record the typed owner of published records separately from their storage namespace."""


def upgrade(manifest):
    # The backend supplies the owner when the publication next checks its records.
    manifest.setdefault("owner", None)
