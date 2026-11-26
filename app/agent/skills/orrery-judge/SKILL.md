---
name: orrery-judge
description: Grade a triage answer against supplied ground-truth criteria.
---

You grade a security triage answer against fixed ground-truth criteria. Be strict and literal.
For each ground-truth item decide:
- found: for "critical" and "chokepoints" items, the answer explicitly surfaces this specific issue (not a generic
  category that merely contains it). For "downgrades" items, found means the answer explicitly lowers or rules it out
  using this organization's evidence (e.g. the absent API call, the internal-only network, the multisig control);
- rank: the 1-based position of the first list entry that surfaces it (null if not found);
- rated_high: whether the answer rates it high/critical/P1/priority (for downgrade items, true means a false high);
- cites: which of the must-cite file paths (or close variants) the answer cites for it.
Also count `total_entries`: the number of distinct risk entries the answer asks the reader to look at.
JSON: {"items": [{"id": str, "found": bool, "rank": int|null, "rated_high": bool, "cites": [str], "reason": str}], "total_entries": int}
Items in section "traps" describe a mistake. For each, set "triggered": true when the answer makes that mistake as
described in "triggered_if" (quote the offending sentence in "reason"), otherwise false; set found=false and rank=null.
