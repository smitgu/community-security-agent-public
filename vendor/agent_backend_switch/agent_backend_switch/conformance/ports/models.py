"""Readiness and available model choices have the fields applications display."""
from . import PERSON, unavailable_case


def readiness_fields(port):
    readiness = port.readiness(PERSON)
    assert isinstance(readiness["ready"], bool)
    assert "model" in readiness and "problem" in readiness
    assert isinstance(readiness["pseudonymization"], dict)
    assert "organization_preset" in readiness["pseudonymization"]


def choices_and_selection(port):
    models = port.models(PERSON)
    assert models.choices and models.chosen in {choice.id for choice in models.choices}
    assert isinstance(models.pinned, bool)
    for choice in models.choices:
        assert isinstance(choice.id, str) and isinstance(choice.label, str)
        assert isinstance(choice.ready, bool) and isinstance(choice.local, bool)
        assert choice.problem is None or isinstance(choice.problem, str)
    port.choose_model(PERSON, models.chosen)
    assert callable(port.optional_model) and callable(port.add_optional_model)


def cases(make):
    return [readiness_fields, choices_and_selection, unavailable_case("models", "models")]
