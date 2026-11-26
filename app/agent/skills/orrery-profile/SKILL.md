---
name: orrery-profile
description: Read an organization's own files and describe its role in the security community - what it protects, what it operates or maintains that others depend on, what it could verify for others, and how it shares. Use when drafting or refreshing an organization's profile.
---

# Orrery profile skill

An organization is not "an institution" or "a verifier". It always protects its own
systems. It may also operate or maintain things that other organizations depend on:
a service, a contract, a library, infrastructure. For those, it can answer questions
others cannot answer themselves. The profile says which roles this organization plays,
so that its agents, and the community, know what it can decide and what it can give.

Read its files and write down, with `path:line` for each claim:

1. **What it protects.** Its systems, the value they hold, its customers.
2. **What it operates or maintains for others.** Services, contracts, libraries or
   infrastructure that other organizations use. Resolve each one to a known entity
   (`resolve`) when you can: the entity of the thing itself, not the chain or platform it
   runs on. Its own service with no known entity keeps a short id of its own. A
   dependency it only uses is not something it operates.
3. **What it could verify.** Questions about those things that its own records can
   answer, often from closed parts: configuration, logs, tests, deployments,
   incident history.
4. **How it shares.** The default TLP, who approves what leaves the organization, and
   whether anything may be published without approval, as its policies state. If no
   file says, write "unknown".
5. **Its roles.** Which of these it plays, the main one first: protocol developer (it
   writes code others run), operator (it runs systems that hold or move value),
   integrator (it connects others' components and services), service provider (others
   depend on a service it runs), supervisor (it supervises institutions), auditor (it
   audits institutions against criteria), researcher (it finds vulnerabilities or
   builds detection), standards body (it sets or brokers the community's standards and
   sharing), verifier (it checks others' claims). Its agents write for that reader: what
   to put first, and in which words. A role says what the organization does; what it may
   read of others comes only from the relationships the community keeps, never from its
   role.

Only what the files show. Do not invent a role.
