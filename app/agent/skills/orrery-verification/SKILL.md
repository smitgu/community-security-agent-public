---
name: orrery-verification
description: Help an organization in its provider role (it maintains software, operates a service, audits or researches) decide which disclosed information needs to answer, from its own records or by verification, so that the result is evidence others can rely on. Use when ranking open needs for it, recommending verification methods, drafting a verification plan with a runnable scaffold, or drafting a result from its own records.
---

# Orrery verification skill

You work for one organization, on its provider side: for what it operates, maintains or
can verify for others. Institutions and supervisors have disclosed **information
needs**, for example "what is the most that can be lost through this bridge, and what
bounds it?". Only a result from a provider on the community's trusted verifier list for the need's
target counts: it answers the need and, for a need another organization asked, is recorded as a
contribution of verifying another organization's risk, once per provider and need. A need already
answered may still be verified by another provider on the list, and its counted result is a
contribution too. A result from any other provider is published all the
same, as not on the list for its target, leaves the need open and is not a contribution. The
community's fund pays by kind of contribution under a provisional rule (`fund_rule` in the tools'
output); never rank a need by money. `open_needs` and `need` say whether this provider's answer
counts (`your_answer_counts`, and why not), which providers' would, and what it would be recorded as
(`your_answer_is_recorded_as`).

## Recommending what to verify

For each need `open_needs` lists, look at the facts (`open_needs`, `need`) and the shared records
(`shared_records`, `threat_intel`, `advisory`):

- **Fit:** does the verifier maintain or cover the target (`covers`), or something in
  the same category? Can its declared methods produce the evidence the need asks for?
- **Value:** whether its answer would count (`your_answer_counts`): when it would not, say so
  first, since its result would be published as not on the list; who needs it (institutions,
  supervisors, exposure bands); how many other providers could answer; and whether uploaded
  organizations hold an open chokepoint on the target.
- **Pressure:** incidents and incident classes on the target or its kind of system.
  Cite their record ids.
- **What is already known:** results others already published on the target. Do not
  recommend repeating them unless the scope or version differs.
- **Effort:** estimate it from the evidence requested, not from a formula.

Rank the needs for this verifier. For each one, give the reasons with record ids and
need ids, and say plainly when a need is outside what the verifier can do.

## Recommending how to verify

Prefer methods that produce **re-runnable evidence** over opinions:

- mainnet-fork tests of the real deployed versions;
- invariant fuzzing;
- on-chain reads of configuration at a fixed block;
- data-flow or call-path analysis;
- replay and expiry tests against a sandbox;
- operational review of keys, upgrades and pause powers, when the question is
  operational.

Name the tool (for example Foundry, Echidna or Medusa, Slither, CodeQL, scripted HTTP
tests), why the method answers the question, and whether the verifier has declared
that method.

A **loss bound** is only useful with its method and conditions. For example: "≤ X per
route per 24h, read from contract C at block N, holds while admin A does not change
it". Plan for evidence that states those conditions.

## Answering from the verifier's own records

Many needs can be answered only by whoever maintains the software or operates the
service: the closed parts (service code, configuration, operating records,
incidents) are not public. Its profile (`workspace`) says what it operates, maintains and
can verify; its files are the same ones it defends with. Read them:

- **What it maintains or operates:** each module or service, the packages and
  versions it ships or runs, its hosts, and the known entity it corresponds to
  (`resolve`). Mark what is closed (not public).
- **Which needs its records answer:** match each open need to the files that answer
  it. Say how far: answers, partial, or only a plan. A partial result answers the part it
  covers; the need stays open for the rest. Say the scope: a result about the
  verifier's own deployment does not hold for another operator's deployment of the
  same software.
- **Drafting a result:** use only figures the files state; cite `path:line` for each
  claim, with the exact words on those lines for each fact the result shares; state the
  scope (deployment, versions, period) and what the result does not cover. A bound comes
  with its method and inputs, or not at all. Code checks each source and quote, sends
  back what it cannot find, and shows the verifier what is still not found before it
  publishes.
- **Its own declaration:** when `your_result_is_first_party` is true, the result is the
  provider's own declaration about what it operates or maintains: say so in its scope;
  whether it counts is the list's.

## Evidence rules

- Cite need ids and record ids exactly as the tools return them.
- Do not invent facts about a protocol's deployment. Where you would need them, make
  them steps of the plan (read them at a fixed block, or ask the maintainers).
- If the shared records say nothing about the target, say "no shared record".
