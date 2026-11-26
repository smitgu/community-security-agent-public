"""Public disclosure cases for replacements, masks, explicit limits and continuation."""
from dataclasses import replace
import re

from ...ports.disclosure import DisclosureRequest, Pattern, Term
from . import PERSON, unavailable_case


def _request(texts, **changes):
    return replace(DisclosureRequest(texts, {}, "replace", (), (), frozenset(), None), **changes)


def listed_terms_and_repeated_values(port):
    answer = port.prepare(PERSON, _request({"title": "North Plant", "body": "north plant / North"},
        terms=(Term("North", "PLACE"), Term("North Plant", "PROJECT"))))
    assert answer.texts == {"title": "[[PROJECT:1]]", "body": "[[PROJECT:1]] / [[PLACE:1]]"}
    assert len(answer.replacements) == 2
    entry = next(item for item in answer.replacements if item["category"] == "PROJECT")
    assert set(entry["texts"]) == {"title", "body"} and entry["original"] == "North Plant"


def masks_keep_no_original(port):
    answer = port.prepare(PERSON, _request({"body": "North / North"}, default_mode="mask",
        terms=(Term("North", "PLACE"),)))
    assert answer.texts == {"body": "[[PLACE]] / [[PLACE]]"}
    assert answer.replacements == ()
    assert answer.masked == ({"marker": "[[PLACE]]", "category": "PLACE", "count": 2, "texts": ["body"]},)
    assert not any(entry["value"] == "North" for entry in (answer.mapping or {}).get("entries", []))


def secrets_override_modes_and_keep(port):
    secret = "ghp_" + "a" * 36
    answer = port.prepare(PERSON, _request({"body": secret}, default_mode="keep",
        modes={"SECRET": "keep"}, keep=frozenset({secret})))
    assert answer.texts.keys() == {"body"}
    assert re.fullmatch(r"\[\[[A-Za-z][A-Za-z0-9_]*\]\]", answer.texts["body"])
    assert answer.replacements == () and all("original" not in item for item in answer.masked)
    assert secret not in repr((answer.masked, answer.mapping, answer.notice))


def patterns_honor_groups_and_modes(port):
    answer = port.prepare(PERSON, _request({"body": "code=first mask=second keep=third"},
        patterns=(Pattern("CODE", r"code=(?P<value>\w+)"), Pattern("MASK", r"mask=(?P<value>\w+)"),
                  Pattern("KEPT", r"keep=(?P<value>\w+)")), modes={"MASK": "mask", "KEPT": "keep"}))
    assert answer.texts == {"body": "code=[[CODE:1]] mask=[[MASK]] keep=third"}


def mapping_continues_numbering_and_preserves_markers(port):
    mapping = {"version": 1, "format": "[[{type}:{n}]]", "entries": [
        {"value": "Old code", "placeholder": "[[TERM:2]]"}], "counters": {"TERM": 4}}
    answer = port.prepare(PERSON, _request({"body": "[[TERM:7]] Old code New code"}, mapping=mapping,
        terms=(Term("Old code", "TERM"), Term("New code", "TERM"))))
    assert answer.texts == {"body": "[[TERM:7]] [[TERM:2]] [[TERM:8]]"}
    assert answer.mapping["counters"]["TERM"] == 8 and mapping["counters"]["TERM"] == 4


def preparing_twice_preserves_text(port):
    first = port.prepare(PERSON, _request({"body": "North admin@example.org 192.0.2.8"},
        terms=(Term("North", "PLACE"),)))
    second = port.prepare(PERSON, _request(first.texts, mapping=first.mapping, terms=(Term("North", "PLACE"),)))
    assert second.texts == first.texts


def keep_values_yield_to_listed_terms(port):
    answer = port.prepare(PERSON, _request({"body": "public@example.org private@example.org North Northern"},
        keep=frozenset({"public@example.org", "North"}), terms=(Term("North", "PLACE"),)))
    assert answer.texts == {"body": "public@example.org [[EMAIL_ADDRESS:1]] [[PLACE:1]] Northern"}


def provider_identifies_itself_and_returns_a_notice(port):
    info = port.describe()
    assert info.name and info.implementation and info.note and isinstance(info.does_not_look_for, tuple)
    answer = port.prepare(PERSON, _request({"body": "A plain sentence."}))
    assert answer.texts == {"body": "A plain sentence."} and isinstance(answer.notice, str)


def cases(make):
    return [listed_terms_and_repeated_values, masks_keep_no_original, secrets_override_modes_and_keep,
            patterns_honor_groups_and_modes, mapping_continues_numbering_and_preserves_markers,
            preparing_twice_preserves_text, keep_values_yield_to_listed_terms,
            provider_identifies_itself_and_returns_a_notice, unavailable_case("disclosure", "prepare")]
