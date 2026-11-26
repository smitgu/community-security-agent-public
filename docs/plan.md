# Product Plan

This is a living plan for ideas about what Community Security Agent should
become. Contributors are welcome to add one short idea from their own
perspective. A complete design is not required.

## Add an idea

Copy this format under **Ideas to shape** and open a pull request:

```markdown
### Short idea title

**Perspective:** Who would benefit?

**Today:** What happens now?

**Ideally:** What should be possible?

**Why it matters:** Why is this valuable?
```

Ideas are proposals, not commitments. After review, an idea can move to
**Agreed direction** with a short description of what success looks like.

## What works today

- Read an organization's files and keep an inventory of what it runs and depends on.
- Match public advisories, incidents and indicators to that inventory.
- Triage with your own agent: priorities, chokepoints and ruled-out items, each with its evidence.
- Review and overrule findings, with the reason and the reviewer on record.
- Draft, check and share findings between the sample organizations of one installation.

## Ideas to shape

### Strengthen the ecosystem feedback loop

**Perspective:** Community contributor

**Today:** Findings can be shared, but provenance, review, and reuse need a
clearer workflow.

**Ideally:** Let organisations and experts share traceable findings and
assessments that improve later matching and evaluation.

**Why it matters:** Shared evidence becomes more useful when others can verify
and reuse it.

**Where it stands (0.6):** Inside one installation, a disclosed need reaches the providers that cover its
target, and a shared record keeps its publisher, source, time and content hash. How a disclosed uncertainty
reaches people who can verify it beyond one installation is open.

### Traceable provenance for shared findings

**Perspective:** Community contributor / receiving organisation

**Today (as written for the August 2026 prototype):** A synced finding keeps only "Discourse Topic #N"; publisher, time, and the
original evidence hash are lost, and every `[INCIDENT]` post is trusted equally.

**Ideally:** Every IoC carries a provenance record (source kind, publisher, topic/post id,
content hash, fetched_at) and a trust weight that is computed when the feed is read, from
corroboration by other organisations, rather than stored as an editable score.

**Why it matters:** Prioritisation and evidence views are only as good as the provenance
underneath; corroboration is what lets an organisation act on a stranger's finding.

**Where it stands (0.6):** The Discourse flow is gone. A shared record carries its publisher, its source
and time, and a content hash. A trust weight computed from corroboration is not built.

## Agreed direction

Move reviewed ideas here when they are ready to guide implementation. Include a
brief statement of what success looks like and link any related issue or pull
request.

### Prioritise what matters to one organisation

**Success looks like:** findings are matched to the organization's own inventory, the team sees a short
list of priorities with reasons, and a downgrade keeps its reason and who made it. Release 0.6 does this
([How Orrery decides](HOW-IT-DECIDES.md), sections 2 to 6). Still open: a table of which controls cover
which indicator categories.

### Turn raw reports into usable assessments

**Success looks like:** an agent drafts the assessment from the evidence, act-by dates come from code,
and a person reviews the result. Release 0.6 does this ([How Orrery decides](HOW-IT-DECIDES.md), sections
5 and 6). Still open: stored per-factor scores, and a human sign-off as a condition of acting.
