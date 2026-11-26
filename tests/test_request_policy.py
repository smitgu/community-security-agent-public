"""Non-Task requests retain their settings floor."""


def _readiness(preset, *, below=False, floor="off", decided_by="installation"):
    return {"ready": True, "pseudonymization": {"preset": "off", "decided_by": decided_by,
        "organization_preset": preset, "below_minimum": below, "installation": {"organization_minimum": floor}}}


def test_scalar_pseudonymization_minimum_preserves_the_organization_and_higher_floor():
    from risk_triage.request_policy import pseudonymization_minimum

    for preset in ("off", "audit"):
        assert pseudonymization_minimum(_readiness(preset)) is None
        assert pseudonymization_minimum(_readiness(preset, decided_by="person")) is None
        assert pseudonymization_minimum(_readiness(preset, below=True, floor="standard")) == "standard"
    assert pseudonymization_minimum(_readiness("off", below=True, floor="audit")) is None
    for preset in ("standard", "strict", None):
        assert pseudonymization_minimum(_readiness(preset)) == "standard"
    for unknown in (None, {}, {"ready": False}, {"ready": True, "pseudonymization": None}):
        assert pseudonymization_minimum(unknown) == "standard"
