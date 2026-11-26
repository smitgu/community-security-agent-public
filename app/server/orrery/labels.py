"""Cluster taxonomy and address-to-cluster lookup for the globe."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
COHORTS = 6


@dataclass
class Cluster:
    id: str
    name: str
    category: str
    layer: str = "chain"
    aliases: list[str] = field(default_factory=list)
    addresses: list[str] = field(default_factory=list)
    mint_of: list[str] = field(default_factory=list)
    cohort: int | None = None
    feed: str | None = None
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)


class LabelIndex:
    """Maps addresses to clusters and lays the clusters out on the sphere."""

    def __init__(self, path: Path | None = None) -> None:
        raw = yaml.safe_load((path or DATA_DIR / "clusters.yaml").read_text(encoding="utf-8"))
        self.categories: dict[str, dict] = raw["categories"]
        self.clusters: dict[str, Cluster] = {}
        for c in raw["clusters"]:
            cl = Cluster(
                id=c["id"],
                name=c["name"],
                category=c["category"],
                layer=c.get("layer", "chain"),
                aliases=[a.lower() for a in c.get("aliases") or []],
                addresses=[a.lower() for a in c.get("addresses") or []],
                mint_of=c.get("mint_of") or [],
                cohort=c.get("cohort"),
                feed=c.get("feed"),
            )
            self.clusters[cl.id] = cl
        self.by_address: dict[str, str] = {}
        for cl in self.clusters.values():
            for a in cl.addresses:
                self.by_address[a] = cl.id
        self.mint_cluster: dict[str, str] = {}
        for cl in self.clusters.values():
            for sym in cl.mint_of:
                self.mint_cluster[sym] = cl.id
        self.cohort_ids = [cl.id for cl in sorted(
            (c for c in self.clusters.values() if c.cohort is not None), key=lambda c: c.cohort or 0)]
        self._layout()

    def add_feed_addresses(self, feed: str, addresses: list[str]) -> int:
        target = next((c for c in self.clusters.values() if c.feed == feed), None)
        if target is None:
            return 0
        n = 0
        for a in addresses:
            a = a.lower()
            if a not in self.by_address:
                self.by_address[a] = target.id
                target.addresses.append(a)
                n += 1
        return n

    def cluster_for(self, address: str | None, token: str | None = None) -> str:
        if not address:
            return self.cohort_ids[0]
        a = address.lower()
        if a == "0x" + "0" * 40 and token and token in self.mint_cluster:
            return self.mint_cluster[token]
        hit = self.by_address.get(a)
        if hit:
            return hit
        return self.cohort_ids[int(a[-4:], 16) % COHORTS]

    def is_labeled(self, address: str | None) -> bool:
        return bool(address) and address.lower() in self.by_address

    def find_by_alias(self, text: str) -> list[str]:
        """Clusters whose alias appears as a whole word in `text` (case-insensitive).

        A match inside a longer match is dropped, so "Coinbase CDP facilitator"
        resolves to the facilitator, not to the Coinbase exchange."""
        import re

        t = text.lower()
        spans = []
        for cl in self.clusters.values():
            for al in cl.aliases + [cl.name.lower()]:
                if len(al) < 3:
                    continue
                for m in re.finditer(r"(?<![a-z0-9])" + re.escape(al) + r"(?![a-z0-9])", t):
                    spans.append((m.start(), m.end(), cl.id))
        out = []
        for a, b, cid in spans:
            if any((a2 <= a and b <= b2) and (b2 - a2) > (b - a) and cid2 != cid for a2, b2, cid2 in spans):
                continue
            if cid not in out:
                out.append(cid)
        return out

    AMBIGUOUS = {"base", "usdt", "usdc", "dai", "0x", "cow", "safe", "spark", "across", "frontend", "dns", "domain", "kms", "mpc"}

    def find_by_name_prefix(self, name: str) -> list[str]:
        """Clusters an incident *name* refers to: the name must start with the
        cluster's name or a distinctive alias (stricter than ``find_by_alias``)."""
        import re

        n = name.lower().strip()
        out = []
        for cl in self.clusters.values():
            if cl.category in ("unlabeled",):
                continue
            for al in [cl.name.lower()] + cl.aliases:
                if len(al) < 4 and al not in ("okx", "1inch"):
                    continue
                if al in self.AMBIGUOUS and not re.fullmatch(re.escape(al) + r"( (protocol|bridge|finance|v[0-9]))?", n.split(" — ")[0]):
                    continue
                if re.match(re.escape(al) + r"(?![a-z0-9])", n):
                    out.append(cl.id)
                    break
        return out

    # ------------------------------------------------------------------ layout
    def _layout(self) -> None:
        """Deterministic placement: categories own regions of the sphere.

        Category centres are spread with a Fibonacci lattice; the clusters of a
        category fan out around their centre. Off-chain services sit on a tilted
        orbit instead of the sphere.
        """
        chain_cats = [k for k in self.categories if k != "infra"]
        n = len(chain_cats)
        golden = math.pi * (3 - math.sqrt(5))
        centres: dict[str, tuple[float, float, float]] = {}
        for i, cat in enumerate(chain_cats):
            y = 1 - (i + 0.5) / n * 2
            r = math.sqrt(1 - y * y)
            th = golden * i
            centres[cat] = (math.cos(th) * r, y * 0.92, math.sin(th) * r)
        by_cat: dict[str, list[Cluster]] = {}
        for cl in self.clusters.values():
            by_cat.setdefault(cl.category, []).append(cl)
        for cat, members in by_cat.items():
            if cat == "infra":
                k = len(members)
                for j, cl in enumerate(members):
                    ang = j / k * 2 * math.pi + 0.3
                    x, z = math.cos(ang) * 1.62, math.sin(ang) * 1.62
                    # tilt the orbit by ~18 degrees around the x axis
                    tilt = math.radians(18)
                    y = z * math.sin(tilt)
                    z = z * math.cos(tilt)
                    cl.position = (round(x, 4), round(y, 4), round(z, 4))
                continue
            c = centres[cat]
            k = len(members)
            # orthonormal basis around the centre
            up = (0.0, 1.0, 0.0) if abs(c[1]) < 0.9 else (1.0, 0.0, 0.0)
            u = _norm(_cross(c, up))
            v = _norm(_cross(c, u))
            spread = 0.22 + 0.05 * math.sqrt(k)
            for j, cl in enumerate(members):
                if k == 1:
                    p = c
                else:
                    ang = j * golden * 2.0
                    rad = spread * math.sqrt((j + 0.6) / k)
                    p = _norm(tuple(c[i] + (u[i] * math.cos(ang) + v[i] * math.sin(ang)) * rad for i in range(3)))
                cl.position = (round(p[0], 4), round(p[1], 4), round(p[2], 4))

    def to_json(self) -> dict:
        return {
            "categories": self.categories,
            "clusters": [
                {
                    "id": c.id,
                    "name": c.name,
                    "category": c.category,
                    "layer": c.layer,
                    "position": c.position,
                    "addressCount": len(c.addresses),
                    "aliases": c.aliases,
                }
                for c in self.clusters.values()
            ],
        }


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a):
    m = math.sqrt(sum(x * x for x in a)) or 1.0
    return tuple(x / m for x in a)
