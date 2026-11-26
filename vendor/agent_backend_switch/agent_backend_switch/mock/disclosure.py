"""Deterministic local disclosure preparation with explicit limits and no retained state."""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re

from ..ports.disclosure import DisclosureRequest, DisclosureUnavailable, Prepared, ProviderInfo

_FORMAT = "[[{type}:{n}]]"
_NOTICE = "The trial's provider does not look for names, places or other personal data."
_SECRET_TYPES = frozenset({"SECRET", "CREDENTIAL"})
_MODES = frozenset({"replace", "mask", "keep"})
_MARKER = re.compile(r"\[\[[^\[\]\r\n]*\]\]")
_PLACEHOLDER = re.compile(r"\[\[([A-Z][A-Z0-9_]*):([1-9][0-9]*)\]\]")
_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?![\w-]|\.[A-Za-z0-9])")
_IP = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\d)|(?<![\w:])[0-9A-Fa-f]*:[0-9A-Fa-f:.]+(?![\w:])")
_FIXED_SECRETS = tuple(re.compile(expression) for expression in (
    r"-----BEGIN (?P<kind>(?:[A-Z0-9]+ )*PRIVATE KEY)-----[\s\S]*?-----END (?P=kind)-----",
    r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])",
    r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{36,}(?![A-Za-z0-9])",
    r"(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]+",
    r"(?<![A-Za-z0-9])AIza[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(?![A-Za-z0-9_-])",
    r"(?i:\bBearer\s+)(?P<value>[A-Za-z0-9._~+/-]{20,}=*)",
    r'''(?i:\b(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*)(?P<value>"[^"\r\n]+"|'[^'\r\n]+'|[^\s,;]+)''',
))


def _category(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", value):
        raise DisclosureUnavailable("A disclosure type must be a name of letters, digits and underscores.")
    return value.upper()


def _matches(compiled, text):
    group = "value" if "value" in compiled.groupindex else 0
    for match in compiled.finditer(text):
        start, end = match.span(group)
        if start >= 0 and end > start:
            yield start, end


def _secrets(text):
    return [span for compiled in _FIXED_SECRETS for span in _matches(compiled, text)]


def _terms(terms):
    compiled = []
    for term in sorted(terms, key=lambda item: len(item.value), reverse=True):
        if term.value:
            compiled.append((_category(term.type), re.compile(r"(?<!\w)" + re.escape(term.value) + r"(?!\w)", re.I)))
    return compiled


def _patterns(patterns):
    compiled = []
    for pattern in patterns:
        try:
            expression = re.compile(pattern.regex)
        except (re.error, TypeError) as exc:
            raise DisclosureUnavailable("A disclosure pattern is invalid; the texts were not prepared.") from exc
        compiled.append((_category(pattern.type), expression))
    return compiled


def _overlaps(start, end, occupied):
    return any(start < other_end and other_start < end for other_start, other_end in occupied)


def _merged(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _outside_markers(start, end, markers):
    cursor = start
    for left, right in markers:
        if right <= cursor or left >= end:
            continue
        if cursor < left:
            yield cursor, left
        cursor = max(cursor, right)
    if cursor < end:
        yield cursor, end


class _Registry:
    def __init__(self, mapping, texts, sensitive):
        self.entries = {}
        self.counters = {}
        used = {}
        if mapping is not None:
            if not isinstance(mapping, dict) or mapping.get("version") != 1 or mapping.get("format") != _FORMAT:
                raise DisclosureUnavailable("The disclosure mapping has an unsupported version or format.")
            if not isinstance(mapping.get("entries"), list) or not isinstance(mapping.get("counters"), dict):
                raise DisclosureUnavailable("The disclosure mapping needs entries and counters.")
            for category, number in mapping["counters"].items():
                category = _category(category)
                if type(number) is not int or number < 0:
                    raise DisclosureUnavailable("Disclosure mapping counters must be nonnegative integers.")
                self.counters[category] = number
            for entry in mapping["entries"]:
                if not isinstance(entry, dict) or not isinstance(entry.get("value"), str) or not entry["value"]:
                    raise DisclosureUnavailable("A disclosure mapping entry needs a value and placeholder.")
                placeholder = entry.get("placeholder")
                match = _PLACEHOLDER.fullmatch(placeholder) if isinstance(placeholder, str) else None
                if match is None:
                    raise DisclosureUnavailable("A disclosure mapping entry has an invalid placeholder.")
                category, number = match.group(1), int(match.group(2))
                self.counters[category] = max(number, self.counters.get(category, 0))
                if category in _SECRET_TYPES or sensitive(entry["value"]):
                    continue
                folded = entry["value"].casefold()
                if (folded in self.entries and self.entries[folded]["placeholder"] != placeholder
                        or placeholder in used and used[placeholder] != folded):
                    raise DisclosureUnavailable("The disclosure mapping assigns conflicting placeholders.")
                self.entries.setdefault(folded, {"value": entry["value"], "placeholder": placeholder})
                used[placeholder] = folded
        for text in texts.values():
            for match in _PLACEHOLDER.finditer(text):
                category, number = match.group(1), int(match.group(2))
                self.counters[category] = max(number, self.counters.get(category, 0))

    def replace(self, value, category):
        folded = value.casefold()
        if folded not in self.entries:
            number = self.counters.get(category, 0) + 1
            self.counters[category] = number
            self.entries[folded] = {"value": value, "placeholder": f"[[{category}:{number}]]"}
        entry = self.entries[folded]
        category = _PLACEHOLDER.fullmatch(entry["placeholder"]).group(1)
        return entry, category

    def export(self, masked_values):
        return {"version": 1, "format": _FORMAT,
                "entries": [dict(entry) for folded, entry in self.entries.items() if folded not in masked_values],
                "counters": dict(self.counters)}


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    category: str
    mode: str


def _builtins(text):
    for start, end in _matches(_EMAIL, text):
        yield start, end, "EMAIL_ADDRESS"
    for start, end in _matches(_IP, text):
        end = start + len(text[start:end].rstrip("."))
        try:
            ipaddress.ip_address(text[start:end])
        except ValueError:
            continue
        yield start, end, "IP_ADDRESS"


def _apply(texts, request):
    if request.default_mode not in _MODES or any(mode not in _MODES for mode in request.modes.values()):
        raise DisclosureUnavailable("A disclosure mode must be replace, mask or keep.")
    if not isinstance(texts, dict) or any(not isinstance(text, str) for text in texts.values()):
        raise DisclosureUnavailable("Disclosure texts must be an object of strings.")
    modes = {_category(category): mode for category, mode in request.modes.items()}
    terms, patterns = _terms(request.terms), _patterns(request.patterns)
    secret_patterns = [expression for category, expression in terms + patterns if category in _SECRET_TYPES]

    def secret_spans(text):
        return _merged(_secrets(text) + [span for expression in secret_patterns for span in _matches(expression, text)])

    secret_values = {text[start:end].casefold() for text in texts.values() for start, end in secret_spans(text)}

    def sensitive(value):
        folded = value.casefold()
        return bool(secret_spans(value)) or any(secret in folded or folded in secret for secret in secret_values)

    registry = _Registry(request.mapping, texts, sensitive)
    previous = [(_PLACEHOLDER.fullmatch(entry["placeholder"]).group(1),
                 re.compile(r"(?<!\w)" + re.escape(entry["value"]) + r"(?!\w)", re.I))
                for entry in registry.entries.values()]
    kept = {value.strip().casefold() for value in request.keep if value.strip()}
    listed = {term.value.strip().casefold() for term in request.terms if term.value.strip()}
    replacements, masked, prepared, no_copy, plans = {}, {}, {}, {}, []
    for key, text in texts.items():
        markers = [match.span() for match in _MARKER.finditer(text)]
        occupied = list(markers)
        chosen = []

        def choose(start, end, category, mode, *, listed_term=False):
            if _overlaps(start, end, occupied):
                return
            value = text[start:end]
            if sensitive(value):
                category, mode = "SECRET", "mask"
            elif not listed_term and value.strip().casefold() in kept and value.strip().casefold() not in listed:
                mode = "keep"
            occupied.append((start, end))
            if mode != "keep":
                chosen.append(_Span(start, end, category, mode))
                if mode == "mask":
                    no_copy.setdefault(value.casefold(), category)

        for start, end in secret_spans(text):
            for left, right in _outside_markers(start, end, markers):
                choose(left, right, "SECRET", "mask")
        for category, expression in terms:
            for start, end in _matches(expression, text):
                choose(start, end, category, modes.get(category, request.default_mode), listed_term=True)
        for category, expression in patterns:
            if category not in _SECRET_TYPES:
                for start, end in _matches(expression, text):
                    choose(start, end, category, modes.get(category, request.default_mode))
        for start, end, category in _builtins(text):
            choose(start, end, category, request.default_mode)
        # An earlier mapping recognizes only spans left by this request's current rules.
        for category, expression in previous:
            for start, end in _matches(expression, text):
                choose(start, end, category, modes.get(category, request.default_mode))
        plans.append((key, text, chosen))
    for key, text, chosen in plans:
        pieces, cursor = [], 0
        for span in sorted(chosen, key=lambda item: item.start):
            # A value masked anywhere has no reversible copy elsewhere in the same answer.
            if text[span.start:span.end].casefold() in no_copy:
                span = _Span(span.start, span.end, no_copy[text[span.start:span.end].casefold()], "mask")
            pieces.append(text[cursor:span.start])
            cursor = span.end
            if span.mode == "mask":
                marker = f"[[{span.category}]]"
                pieces.append(marker)
                summary = masked.setdefault(span.category, {"marker": marker, "category": span.category,
                                                           "count": 0, "texts": []})
            else:
                entry, category = registry.replace(text[span.start:span.end], span.category)
                pieces.append(entry["placeholder"])
                summary = replacements.setdefault(entry["placeholder"], {
                    "placeholder": entry["placeholder"], "category": category, "original": entry["value"],
                    "count": 0, "texts": []})
            summary["count"] += 1
            if key not in summary["texts"]:
                summary["texts"].append(key)
        pieces.append(text[cursor:])
        prepared[key] = "".join(pieces)
    return Prepared(prepared, tuple(replacements.values()), tuple(masked.values()), registry.export(no_copy), _NOTICE)


class TrialDisclosure:
    def prepare(self, who, request: DisclosureRequest) -> Prepared:
        return _apply(request.texts, request)

    def describe(self) -> ProviderInfo:
        return ProviderInfo("the trial's provider", "mock", "Prepared on this computer by the local trial's provider: "
                            "your listed terms, the app's own patterns and common secret formats. "
                            "Secrets are removed without a copy.", ("names", "places", "other personal data"))
