"""Reusable cases for port implementations.

An exported factory has signature ``make(folder: Path) -> Port``. The command-line runner gives each case a fresh
folder and removes it afterwards. Factories prepare the case principals: local-trial-user and organizations alpha
and beta. Cases receive the resulting port; they use only its public contract.
"""
from dataclasses import replace

from ...ports import NotAvailable, Principal, Unavailable

PERSON = Principal("person", "local-trial-user", None, "Local trial user")
ALPHA = replace(PERSON, organization="alpha")
BETA = replace(PERSON, organization="beta")


def unavailable_case(name, method):
    def unavailable_answers_not_available_with_its_reason(port):
        try:
            getattr(Unavailable(name, "Not offered by this backend."), method)()
        except NotAvailable as exc:
            assert exc.port == name and exc.reason == "Not offered by this backend."
        else:
            raise AssertionError("The unavailable port answered an operation")
    return unavailable_answers_not_available_with_its_reason
