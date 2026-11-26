"""The verification fund's rule. PROVISIONAL: a placeholder the community has not chosen.

How it decides now (``RULE_TEXT`` says the same, on every screen and in every answer that shows a kind of contribution
or a share): each quarter the fund's total is split by kind of contribution (``SHARES``), then equally among that
quarter's contributions of each kind that the deployment's operator confirmed. A kind with no confirmed contribution
leaves its part unspent, carried to no later quarter. All amounts are simulated.

Who records each kind, and who confirms it, is ``fund.py``'s: the code records a disclosed need (sharing from its own
risk analysis) and a counted result for a need another organization asked (verifying another organization's risk);
the person who approves a report or an advisory chooses its kind; the operator confirms, changes or refuses each, on
the administration screen only.

Not a bounty: no need carries a share of its own, the first answer gets no more than any other, another provider on the
list may still verify a need already answered, and who asked, or how many, changes no amount.

The numbers are provisional, not measured or agreed: they only put the kinds in the order the community's direction
gives them (verifying another's risk, then sharing from one's own analysis, then sharing that is required). Where the
rule is to go is the community's to choose (docs/HOW-IT-DECIDES.md, step 8). Changing it is a new ``RULE_ID``; a
closed quarter keeps the rule it was closed under. Standard library only.
"""
from __future__ import annotations

from collections import Counter

PROVISIONAL = True
RULE_ID = "provisional-1"

TYPES = {
    "verification": "verifying another organization's risk",
    "own-analysis": "sharing from its own risk analysis",
    "required": "sharing an obligation or agreement requires",
}

# provisional: not measured or agreed
SHARES = {"verification": 0.5, "own-analysis": 0.3, "required": 0.2}

RULE_TEXT = (
    "Provisional rule: a placeholder the community has not chosen. Each quarter the fund is split by kind of "
    "contribution (verifying another organization's risk 50%, sharing from its own risk analysis 30%, sharing an "
    "obligation or agreement requires 20%), then equally among that quarter's contributions of each kind that the "
    "operator confirmed. Not a bounty: no need carries a share of its own, the first answer gets no more than any other, "
    "and another provider on the list may still verify a need already answered. All amounts are simulated."
)


def quarter(at: str) -> str:
    """The quarter of an ISO time or date: ``2026-10-28T09:00:00Z`` is ``2026-Q4``."""
    return f"{at[:4]}-Q{(int(at[5:7]) - 1) // 3 + 1}"


def split(total: float, confirmed: dict[str, str]) -> dict:
    """A quarter's fund of ``total`` (simulated USDC) over its confirmed contributions (``confirmed``: contribution id
    -> kind): each kind's share and part, how many it has and what each gets, what is unspent, and each contribution's
    amount."""
    counts = Counter(confirmed.values())
    kinds = {}
    for kind, share in SHARES.items():
        part, n = round(total * share, 2), counts.get(kind, 0)
        kinds[kind] = {"share": share, "part": part, "count": n, "each": round(part / n, 2) if n else None}
    return {"total": total, "kinds": kinds, "unspent": round(sum(k["part"] for k in kinds.values() if not k["count"]), 2),
            "amounts": {cid: kinds[kind]["each"] for cid, kind in confirmed.items() if kind in kinds}}


def described() -> dict:
    """The rule as every answer that shows a kind of contribution or a share carries it."""
    return {"provisional": PROVISIONAL, "rule": RULE_ID, "text": RULE_TEXT, "types": TYPES, "shares": SHARES}
