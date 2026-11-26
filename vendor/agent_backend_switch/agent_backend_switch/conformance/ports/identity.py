"""Identity responses contain the fields applications read for people and organizations."""
from . import ALPHA, PERSON, unavailable_case


def person_and_organizations(port):
    me = port.me(PERSON)
    assert isinstance(me["subject_id"], str) and isinstance(me["role"], str)
    assert isinstance(me["organizations"], list)
    organizations = port.my_organizations(PERSON)["organizations"]
    assert all(isinstance(item["alias"], str) and isinstance(item["name"], str) for item in organizations)
    info = port.organization(ALPHA)
    assert info["organization"] == "alpha" and isinstance(info["name"], str)
    assert isinstance(info["administrator"], bool) and isinstance(info["platform_administrator"], bool)
    assert isinstance(port.administers(PERSON, "alpha"), bool)
    assert isinstance(port.platform_administrator(PERSON), bool)


def standing_services_and_sign_out(port):
    standing = port.standing(PERSON, "alpha")
    assert standing is None or isinstance(standing, str)
    service = port.service("alpha")
    assert service.kind == "service" and service.subject and service.organization == "alpha"
    standing = port.service_standing("alpha")
    assert standing is None or isinstance(standing, str)
    assert isinstance(port.sign_out(PERSON), dict)


def cases(make):
    return [person_and_organizations, standing_services_and_sign_out, unavailable_case("identity", "me")]
