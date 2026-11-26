"""community.json: the verification fund on a provisional rule, by kind of contribution, never by need. The pool's
weights go, and so does the ledger of what the removed rule paid each need's first counted result (simulated amounts:
which result answered each need stays on the need and the result). Each contribution is recorded on its record,
awaiting the operator's review, in the quarter of the record's own time: a member's signal on a need (sharing from
its own risk analysis), the first counted result of each provider for each need another organization asked
(verifying another organization's risk; the provider's organization is the one its id names, ``org-<alias>``, whether
the directory still lists it or not), a report or advisory (sharing from its own risk analysis). One dated before the
fund's first quarter is recorded all the same, as what was done; that quarter, before the fund, is neither reviewed
nor paid. Each asker's top-up goes."""
import json
import secrets


def _new(kind, at):
    return {"id": f"CT-{secrets.token_hex(6)}", "type": kind, "at": at}


def upgrade(root):
    path = root / "community.json"
    if not path.exists():
        return
    d = json.loads(path.read_text(encoding="utf-8"))
    pool = d.pop("pool", None) or {}
    d["fund"] = {"name": pool.get("name") or "Community verification fund", "funded_by": pool.get("funded_by") or "",
                 "total_usdc_per_quarter": pool.get("total_usdc") or 0, "since": pool.get("period") or "2026-Q4",
                 "closed": []}
    d["ledger"] = []  # what the removed rule paid (simulated); which result answered each need stays on both
    sample = {m.get("id") for m in d.get("members") or [] if m.get("sample")}
    askers = {}
    for n in d.get("needs") or []:
        askers[n.get("id")] = {s.get("from") for s in n.get("requesters") or []} - {None}
        for s in n.get("requesters") or []:
            s.pop("sponsor_usdc", None)
            if s.get("from") and s["from"] not in sample:
                s["contribution"] = _new("own-analysis", s.get("at"))
    seen = set()
    for f in sorted(d.get("findings") or [], key=lambda f: str(f.get("at") or "")):
        key = (f.get("verifier_id"), f.get("request_id"))
        vid = str(f.get("verifier_id") or "")
        mine = vid[4:] if vid.startswith("org-") else None  # a sample entry of the directory: no organization
        if (f.get("verification") or {}).get("status") == "verified" and key not in seen and mine \
                and askers.get(f.get("request_id"), set()) - {mine}:
            seen.add(key)
            f["contribution"] = _new("verification", f.get("at"))
    for r in d.get("reports") or []:
        r["contribution"] = _new("own-analysis", r.get("at"))
    path.write_text(json.dumps(d, indent=1), encoding="utf-8")
