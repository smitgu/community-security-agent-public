"""One local person administers every organization served by the trial."""
from __future__ import annotations

from collections.abc import Callable

from ..ports import NotAvailable, Principal


class MockIdentity:
    def __init__(self, app: str, organizations: Callable[[], dict[str, str]], *, own_space: str | None = None):
        self.app, self.organizations, self.own_space = app, organizations, own_space

    def _organizations(self):
        return [{"alias": alias, "name": name, "role": "administrator"}
                for alias, name in sorted(self.organizations().items())]

    def me(self, who: Principal) -> dict:
        return {"subject_id": "local-trial-user", "name": "Local trial user", "role": "administrator",
                "organizations": self._organizations(), "gateway": {"local": False}}

    def organization(self, who: Principal) -> dict:
        return {"organization": who.organization, "name": self.organizations().get(who.organization),
                "administrator": True, "platform_administrator": True,
                "groups": ["/admins"] if who.organization else []}

    def organization_settings(self, who: Principal) -> dict:
        raise NotAvailable("identity", "Organization policy: not available in the local trial.")

    def my_organizations(self, who: Principal) -> dict:
        return {"organizations": self._organizations()}

    def administers(self, who: Principal, organization: str) -> bool:
        return organization in self.organizations() or organization == self.own_space

    def platform_administrator(self, who: Principal) -> bool:
        return True

    def standing(self, subject: Principal, space: str) -> str | None:
        return None

    def service(self, organization: str) -> Principal:
        return Principal("service", f"local-service-{organization}", organization,
                         f"{self.app}'s own work for {organization}")

    def service_standing(self, organization: str) -> str | None:
        return None

    def sign_out(self, who: Principal) -> dict:
        return {}

    def session_ended(self, logout_token: str) -> dict:
        return {}
