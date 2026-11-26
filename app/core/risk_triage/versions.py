"""Package versions and version ranges, compared as each ecosystem orders them.

* npm, crates.io and Go modules: Semantic Versioning 2.0.0, with the precedence of its section 11. Major, minor and
  patch compare as numbers; a pre-release comes before its release; pre-release identifiers compare one by one, a
  numeric one as a number and below an alphanumeric one (those in ASCII order), and more identifiers come after
  fewer when the ones before are equal: ``1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta < 1.0.0-beta <
  1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0``. Build metadata (``+...``) is ignored.
* PyPI: PEP 440, through ``packaging.version``: ``4.2rc1`` is a pre-release of ``4.2``, and epochs, post-releases
  and development releases come in their order.

A range is an ``Interval``: a lower and an upper bound, each included or not, and either one absent (unbounded).
That answers the two questions triage asks: is this exact version affected (``Interval.contains``), and can this
declared range resolve to an affected version (``Interval.intersects``)? A declared range is a union of intervals
(npm's ``||``). A version or a declared range that the ecosystem's rules cannot read is None, and the caller says it
was not compared (``tools._version_check``): it is never taken as unaffected.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

from packaging.version import InvalidVersion
from packaging.version import Version as Pep440Version

_NUM = re.compile(r"[0-9]+")
_ID = r"[0-9A-Za-z-]+"
# a version as npm, Cargo and Go write one: 1, 1.2, 1.2.3, x or * for a missing part, a pre-release and build metadata
_SEMVER = re.compile(rf"v?(\d+|[xX*])(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:-({_ID}(?:\.{_ID})*))?(?:\+{_ID}(?:\.{_ID})*)?")


@total_ordering
@dataclass(frozen=True, eq=False)
class SemVer:
    """A version under Semantic Versioning 2.0.0 (build metadata dropped: it plays no part in precedence)."""

    major: int
    minor: int
    patch: int
    pre: tuple[str, ...] = ()

    def key(self) -> tuple:
        ids = tuple((0, int(x), "") if _NUM.fullmatch(x) else (1, 0, x) for x in self.pre)
        return (self.major, self.minor, self.patch, 0 if self.pre else 1, ids)

    def __eq__(self, other) -> bool:
        return isinstance(other, SemVer) and self.key() == other.key()

    def __lt__(self, other) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self.key() < other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}" + ("-" + ".".join(self.pre) if self.pre else "")


def _floor(major: int, minor: int, patch: int) -> SemVer:
    """The lowest version of ``major.minor.patch``: its lowest pre-release (``-0``), as npm writes an upper bound."""
    return SemVer(major, minor, patch, ("0",))


@dataclass(frozen=True)
class Interval:
    """Versions from ``lo`` to ``hi``: ``lo`` included unless ``lo_open``, ``hi`` included only when ``hi_closed``;
    None is unbounded on that side."""

    lo: object = None
    hi: object = None
    lo_open: bool = False
    hi_closed: bool = False

    def contains(self, v) -> bool:
        if self.lo is not None and (v < self.lo or (self.lo_open and v == self.lo)):
            return False
        if self.hi is not None and (v > self.hi or (not self.hi_closed and v == self.hi)):
            return False
        return True

    def meet(self, other: Interval) -> Interval:
        """The versions in both (perhaps none: ``empty``)."""
        lo, lo_open = self.lo, self.lo_open
        if other.lo is not None and (lo is None or other.lo > lo or (other.lo == lo and other.lo_open)):
            lo, lo_open = other.lo, other.lo_open
        hi, hi_closed = self.hi, self.hi_closed
        if other.hi is not None and (hi is None or other.hi < hi or (other.hi == hi and not other.hi_closed)):
            hi, hi_closed = other.hi, other.hi_closed
        return Interval(lo, hi, lo_open, hi_closed)

    def empty(self) -> bool:
        if self.lo is None or self.hi is None:
            return False
        return self.lo > self.hi or (self.lo == self.hi and (self.lo_open or not self.hi_closed))

    def intersects(self, other: Interval) -> bool:
        return not self.meet(other).empty()

    def __str__(self) -> str:
        if self.lo is None and self.hi is None:
            return "all versions"
        if self.lo is not None and self.lo == self.hi and not self.lo_open and self.hi_closed:
            return f"= {self.lo}"
        parts = []
        if self.lo is not None:
            parts.append(f"{'>' if self.lo_open else '>='} {self.lo}")
        if self.hi is not None:
            parts.append(f"{'<=' if self.hi_closed else '<'} {self.hi}")
        return ", ".join(parts)


ALL = Interval()


class Scheme:
    """How one ecosystem writes and orders versions: ``parse`` an installed version, read a declared range
    (``spec``), and read an advisory's affected ranges (``osv``)."""

    name = ""

    def parse(self, text: str):
        raise NotImplementedError

    def spec(self, text: str) -> list[Interval] | None:
        raise NotImplementedError

    def osv(self, ranges: list[dict], versions: list[str] | None = None) -> tuple[list[Interval], list[str]]:
        """OSV ``affected[].ranges`` (SEMVER and ECOSYSTEM events, in this ecosystem's order) and its enumerated
        ``versions`` as intervals, with the bounds that could not be read: each one is taken as unbounded on its
        side (the range is read wider, never narrower), and named."""
        out: list[Interval] = []
        unread: list[str] = []

        def bound(text: str):
            v = self.parse(text)
            if v is None:
                unread.append(text)
            return v

        for r in ranges or []:
            if r.get("type") not in ("SEMVER", "ECOSYSTEM"):
                continue
            lo, open_range = None, False
            for ev in r.get("events") or []:
                if "introduced" in ev:
                    lo = None if str(ev["introduced"]) in ("0", "") else bound(str(ev["introduced"]))
                    open_range = True
                elif "fixed" in ev:
                    out.append(Interval(lo, bound(str(ev["fixed"]))))
                    open_range = False
                elif "last_affected" in ev:
                    hi = bound(str(ev["last_affected"]))
                    out.append(Interval(lo, hi, hi_closed=hi is not None))
                    open_range = False
            if open_range:
                out.append(Interval(lo))
        for text in versions or []:
            v = self.parse(str(text))
            if v is not None:  # an enumerated version this ecosystem cannot read cannot be installed under it either
                out.append(Interval(v, v, hi_closed=True))
        return out, unread


class SemVerScheme(Scheme):
    """npm and Go modules; crates.io with ``cargo``: a bare version there is a caret requirement (``1.2`` is
    ``^1.2``), where npm reads it as exactly that version."""

    def __init__(self, name: str, cargo: bool = False):
        self.name = name
        self.cargo = cargo

    def parse(self, text: str) -> SemVer | None:
        p = _partial(text)
        return p[0] if p else None

    def spec(self, text: str) -> list[Interval] | None:
        s = (text or "").strip()
        if s in ("", "*", "x", "X", "latest"):
            return [ALL]
        if re.match(r"[a-z+]+:|git|http", s):  # a git, file, link, workspace or npm: alias source has no version range
            return None
        out = []
        for alt in s.split("||"):
            iv = self._set(alt.strip())
            if iv is None:
                return None
            out.append(iv)
        return out

    def _set(self, s: str) -> Interval | None:
        if s in ("", "*", "x", "X"):
            return ALL
        m = re.fullmatch(r"(\S+)\s+-\s+(\S+)", s)  # a hyphen range: 1.2.3 - 2.3 (both ends included)
        if m:
            lo, hi = _partial(m.group(1)), _partial(m.group(2))
            if not lo or not hi:
                return None
            return Interval(lo[0]).meet(_upto(hi))
        iv = ALL
        for part in re.split(r"[\s,]+", re.sub(r"(>=|<=|~>|[<>=^~])\s+", r"\1", s)):
            if part:
                c = self._comparator(part)
                if c is None:
                    return None
                iv = iv.meet(c)
        return iv

    def _comparator(self, part: str) -> Interval | None:
        m = re.fullmatch(r"(>=|<=|~>|[<>=^~])?(.+)", part)
        op, rest = m.group(1), m.group(2)
        if rest in ("*", "x", "X"):
            return ALL
        p = _partial(rest)
        if p is None:
            return None
        v, given = p
        if op is None:  # npm: that version (or an x-range); Cargo: a caret requirement, unless it has a wildcard
            op = "^" if self.cargo and not re.search(r"[xX*]", rest) else "="
        if op == "=":
            return Interval(v, v, hi_closed=True) if given == 3 else Interval(v).meet(_upto(p))
        if op == "^":
            if given >= 3 and v.major == 0 and v.minor == 0:
                return Interval(v, _floor(0, 0, v.patch + 1))
            if given >= 2 and v.major == 0:
                return Interval(v, _floor(0, v.minor + 1, 0))
            return Interval(v, _floor(v.major + 1, 0, 0))
        if op in ("~", "~>"):
            return Interval(v, _floor(v.major, v.minor + 1, 0) if given >= 2 else _floor(v.major + 1, 0, 0))
        if op == ">=":
            return Interval(v)
        if op == ">":
            return Interval(v, lo_open=True) if given == 3 else Interval(_after(p))
        if op == "<":
            return Interval(None, v if given == 3 else _floor(v.major, v.minor, v.patch))
        if op == "<=":
            return _upto(p)
        return None


def _partial(text: str) -> tuple[SemVer, int] | None:
    """A version as a range writes it, with how many of major, minor and patch it gives (``1.2`` gives two; a
    missing or ``x`` part is 0 and not given). A pre-release needs all three."""
    m = _SEMVER.fullmatch((text or "").strip().lstrip("=").strip())
    if not m:
        return None
    nums = []
    for g in m.groups()[:3]:
        if g is None or not g.isdigit():
            break
        nums.append(int(g))
    pre = tuple(m.group(4).split(".")) if m.group(4) else ()
    if pre and len(nums) < 3:
        return None
    given = len(nums)
    nums += [0] * (3 - given)
    return SemVer(nums[0], nums[1], nums[2], pre), given


def _after(p: tuple[SemVer, int]) -> SemVer:
    """The first release past the parts a partial version gives (``1`` -> ``2.0.0``, ``1.2`` -> ``1.3.0``)."""
    v, given = p
    return SemVer(v.major + 1, 0, 0) if given <= 1 else SemVer(v.major, v.minor + 1, 0)


def _upto(p: tuple[SemVer, int]) -> Interval:
    """Up to and including a version: the version itself when it is whole, else everything below the next one of the
    parts it gives (``<=1.2`` is ``<1.3.0-0``)."""
    v, given = p
    if given == 3:
        return Interval(None, v, hi_closed=True)
    if given == 0:
        return ALL
    nxt = _after(p)
    return Interval(None, _floor(nxt.major, nxt.minor, nxt.patch))


class Pep440Scheme(Scheme):
    """PyPI: PEP 440 versions and specifiers (``==``, ``===``, ``~=``, ``>=``, ``>``, ``<=``, ``<``, ``==1.4.*``;
    clauses separated by commas). An exclusion (``!=``) narrows nothing an interval can say: the range is read
    wider, never narrower."""

    name = "PEP 440"

    def parse(self, text: str) -> Pep440Version | None:
        try:
            return Pep440Version(str(text or "").strip())
        except InvalidVersion:
            return None

    def spec(self, text: str) -> list[Interval] | None:
        s = (text or "").strip()
        if s in ("", "*"):
            return [ALL]
        iv = ALL
        for clause in s.split(","):
            m = re.fullmatch(r"(~=|===|==|!=|<=|>=|<|>)?\s*(\S+)", clause.strip())
            if not m:
                return None
            op, text_v = m.group(1) or "==", m.group(2)
            if op == "!=":
                continue
            if op == "==" and text_v.endswith(".*"):
                base = self.parse(text_v[:-2])
                if base is None:
                    return None
                c = Interval(self._dev0(base.release, base.epoch), self._next(base.release, base.epoch))
            else:
                v = self.parse(text_v)
                if v is None:
                    return None
                if op in ("==", "==="):
                    c = Interval(v, v, hi_closed=True)
                elif op == "~=":
                    if len(v.release) < 2:
                        return None
                    c = Interval(v, self._next(v.release[:-1], v.epoch))
                elif op == ">=":
                    c = Interval(v)
                elif op == ">":
                    c = Interval(v, lo_open=True)
                elif op == "<=":
                    c = Interval(None, v, hi_closed=True)
                else:
                    c = Interval(None, v)
            iv = iv.meet(c)
        return [iv]

    @staticmethod
    def _dev0(release: tuple[int, ...], epoch: int) -> Pep440Version:
        """The lowest version of a release (its first development release)."""
        return Pep440Version(f"{epoch}!{'.'.join(map(str, release))}.dev0")

    @classmethod
    def _next(cls, prefix: tuple[int, ...], epoch: int) -> Pep440Version:
        """The lowest version past every one that starts with ``prefix`` (``1.4`` -> ``1.5.dev0``)."""
        return cls._dev0((*prefix[:-1], prefix[-1] + 1), epoch)


SEMVER = SemVerScheme("Semantic Versioning 2.0.0")
CARGO = SemVerScheme("Semantic Versioning 2.0.0 (Cargo requirements)", cargo=True)
PEP440 = Pep440Scheme()
SCHEMES = {"npm": SEMVER, "Go": SEMVER, "crates.io": CARGO, "PyPI": PEP440}


def scheme_for(ecosystem: str | None) -> Scheme | None:
    """The version rules of an ecosystem Orrery matches (npm, PyPI, Go, crates.io); None for any other."""
    return SCHEMES.get(ecosystem or "")


def is_exact(spec: str) -> bool:
    """Whether an npm dependency names one version (``1.2.3``, ``=1.2.3``, ``v1.2.3-rc.1``), not a range."""
    p = _partial(spec or "") if not re.match(r"\s*[<>^~]", spec or "") else None
    return bool(p and p[1] == 3)
