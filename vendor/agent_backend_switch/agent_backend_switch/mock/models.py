"""The trial's scripted agent answers without using a model."""
from ..ports import NotAvailable, Refused
from ..ports.models import ModelChoice, ModelList

_OPTIONAL_MODELS_UNAVAILABLE = "Optional models: not available in the local trial."


class MockModels:
    def readiness(self, who, model=None):
        return {"ready": True, "model": "mock", "problem": None,
                "pseudonymization": {"organization_preset": None}}

    def models(self, who):
        return ModelList("mock", (ModelChoice("mock", "Mock", True, None, True),), False)

    def choose_model(self, who, model):
        if model != "mock":
            raise Refused(400, "model_not_allowed", "The mock agent offers only mock.")

    def optional_model(self, who, name):
        raise NotAvailable("models", _OPTIONAL_MODELS_UNAVAILABLE)

    def add_optional_model(self, who, name):
        raise NotAvailable("models", _OPTIONAL_MODELS_UNAVAILABLE)
