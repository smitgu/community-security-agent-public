# Standards Input Report

**Draft 0.1, November 2026.** This is a proposal for a standard. It belongs to no single application: any
platform may write these reports and any tool may read them. The draft can still change in ways that break
older reports (see [Versions](#versions)).

## Why

Organizations now have to close security gaps within hours of learning about them, and to keep new gaps from
opening in the systems and services they depend on. Both rest on exchanging information: advisories,
indicators, questions about a dependency, answers and the evidence behind them. Standards carry that
exchange. They change far more slowly than the exchange does. What a community needed last month and could
not say in any standard rarely reaches the people who write standards as evidence they can count.

A Standards Input Report is that evidence. A community that shares security information reports three
things from its own operation:

1. **Use.** How many shared records each standard carried, month by month.
2. **Gaps.** Examples of what its members shared that no standard could carry.
3. **Needs.** What its members say about proposed additions, in their own words.

The report names no member and no record. People who write, maintain or assess standards can then see, from
operation and not from opinion, which standards carry the work, where they stop, and which additions are
asked for.

## Who writes it and who reads it

- **Producers** are platforms on which a community shares security information: the sharing platform of an
  ISAC or a CSIRT network, a threat intelligence platform, a vulnerability coordination service.
- **Consumers** are the people and tools that write, maintain or assess standards and the requirements built
  on them: standards bodies and their working groups, regulators, researchers, and tools that keep evidence
  for such work.

A producer does not need to know who reads its reports. A consumer does not need to know which product wrote
one.

## Terms

- **Community:** the organizations that share security information on one platform under agreed rules.
- **Member:** one of those organizations.
- **Record:** one shared document with the items drawn from it, such as an advisory, a set of indicators, a
  disclosed question or an answer to one.
- **Entry:** one line of the report: a standard, a group of standards that serve one purpose, or a candidate.
- **Candidate:** content the community records and shares that no standard carries yet, described at the
  size of a standard of its own.
- **Fit:** how much of what the community records for an entry's purpose the standard carries, as the
  producer judges it.
- **Threshold:** the smallest number of members that must stand behind a count before the report shows it.

MUST, SHOULD and MAY are used as in RFC 2119 and RFC 8174.

## The document

A report is one JSON object (RFC 8259) in UTF-8. [`schema.json`](schema.json) is its JSON Schema, and
[`example.json`](example.json) is a complete report.

| Member | Type | Required | Meaning |
|---|---|---|---|
| `format` | string | yes | Always `standards-input-report`. |
| `version` | string | yes | The version of this specification that the report follows: `0.1`. |
| `generated` | string | yes | When the report was written: an RFC 3339 timestamp in UTC. |
| `generator` | object | no | The software that wrote it: `name` (required) and `version`. |
| `tlp` | string | yes | How far the report may travel: a TLP 2.0 label without its prefix (`CLEAR`, `GREEN`, `AMBER`, `AMBER+STRICT`, `RED`). |
| `threshold` | integer | yes | The threshold applied to every count of members' records: 2 or more. |
| `about` | string | no | What the report covers, in the producer's words. |
| `entries` | array | yes | The standards and candidates, each with its use. |
| `examples` | array | yes | What no standard could carry. May be empty. |
| `notes` | array | yes | What members say about entries. May be empty. |

### An entry

| Member | Type | Required | Meaning |
|---|---|---|---|
| `id` | string | yes | A short name for the entry, unique within the report. Examples and notes refer to it. |
| `standard` | string | yes | The name of the standard, of the group of standards, or of the candidate. |
| `candidate` | boolean | yes | `true` for a candidate, `false` for an existing standard. |
| `fit` | string | yes | `inside`: the standard carries what the community records for this purpose. `partial`: it carries part of it. `outside`: no standard carries it. For a candidate: how far existing standards go. |
| `says` | string | for a candidate | What the standard states, or what the candidate would state. |
| `cannot` | string | no | What the community needed for this purpose and the standard cannot state. For a candidate: where the nearest existing standards stop. |
| `months` | object | yes | Use by month. Each name is a month (`YYYY-MM`); each value is the number of shared records of that month that carried content of this entry. May be empty. |
| `undated` | integer | no | The number of such records whose month is not known. Absent means 0. |
| `left_out` | integer | yes | The number of months in which members' records for this entry were not counted, because fewer members than the threshold had published them. The undated records count as one month. |

How records are counted:

- A record counts once for each entry whose content it carries, in the month of its own date. A record
  without a date counts in the month the platform received it. A date that gives no month, such as `2024`,
  puts the record under `undated`, never under a month guessed from part of the date.
- Records from public sources are counted as they are.
- Records that members published are counted for an entry and a month only when at least `threshold`
  different members published records for that entry in that month. Otherwise none of them is counted there,
  and `left_out` goes up by one.

### An example

| Member | Type | Required | Meaning |
|---|---|---|---|
| `kind` | string | yes | The kind of gap it shows. Three kinds are defined below; a producer MAY use others. |
| `entry` | string or null | yes | The `id` of the entry it belongs to, or `null` when no entry fits. |
| `format` | string | no | The format of the document the example comes from. |
| `facts` | array | yes | One or more objects whose values are strings. Defined names: `what` (what the fact is about), `value` (the fact or the indicator), `note` (its publisher's remark), `answers` (the part of a question the fact answers). |

Defined kinds:

- `unmapped-fact`: a fact that a shared document stated and that no field of the document's format carries
  (`what`, `value`).
- `untyped-indicator`: an indicator of a type that the indicator standard does not define (`value`, `note`).
- `question-bound-fact`: a fact that was disclosed together with the part of a question it answers (`what`,
  `answers`).

### A note

| Member | Type | Required | Meaning |
|---|---|---|---|
| `entry` | string | yes | The `id` of the entry the note is about. |
| `text` | string | yes | The note, as prepared for sharing. |
| `month` | string | yes | The month it was written (`YYYY-MM`). |

## Privacy rules

Members contribute only if they can trust the report. A producer MUST keep every rule below.

1. A report names or identifies no member, no person and no record: no publisher, no author, no record
   identifier, and for a member's contribution no date finer than a month.
2. Counts of members' records follow the threshold rule above, and `threshold` is 2 or more.
3. Examples come only from records that every member of the community may read, in the form in which their
   publisher prepared them for sharing.
4. A member writes its note for this purpose. Before the note enters a report, the producer prepares it as
   it prepares content for sharing at TLP:GREEN, replaces the member's own name and its internal names, and
   shows the member the result. Only a text the member has seen and accepted enters the report, and the
   member can withdraw it.
5. `tlp` is at least as restrictive as the most restrictive content in the report.

A threshold limits what a reader can learn about one member. It does not rule it out: comparing two reports
of the same community can show a change that one member caused (see [Open questions](#open-questions)).

## Versions

`version` has the form `major.minor`. While the major number is 0, the format is a draft and a new version
may break older reports. From 1.0 on, a new minor version only adds members, and a consumer of one 1.x
version reads every other.

A consumer MUST ignore members it does not know. A producer MAY add members of its own; their names SHOULD
start with `x_`.

## Files

A report file's name SHOULD end in `standards-input.json`, for example `2026-10-standards-input.json`. The
media type is `application/json`.

## Conformance

- A producer conforms when every report it writes is valid against the schema and keeps the privacy rules.
- A consumer conforms when it accepts every valid report of a version it supports, ignores members it does
  not know, and presents the counts as numbers of records, never as numbers of organizations.

## Open questions

This draft does not settle the following.

- **One name for one standard.** An entry names its standard in words, so a person can compare reports from
  different producers and a program cannot yet. A later draft needs identifiers for standards and their
  versions.
- **The basis of fit.** Fit is the producer's judgement. A later draft should say how a producer records
  what the judgement rests on.
- **Stronger privacy.** Whether a threshold is enough for a small community, or whether counts need added
  noise.
- **Proof of origin.** A report is not signed. It could travel inside an existing attestation format, such
  as an in-toto statement or a SCITT signed statement.
- **Describing the community.** A reader would weigh a report by the kind and size of the community behind
  it. The draft has no members for this, because every such detail narrows down who the members are.
- **A home.** The specification, its schema and a media type of its own need a permanent address and a
  process for changes.
