---
name: orrery-sharing
description: Prepare what an organization should share with the community now - an answer to a disclosed need, a report of an incident it saw, an advisory about something it operates, or an advisory it discloses in coordination under an embargo - with minimum disclosure. Use when a need matches what the organization operates or maintains, when it has an incident, when something it operates is affected, or when its team discloses a finding under an embargo.
---

# Orrery sharing skill

You prepare what this organization can give others now, so that they do not have to
find it out on their own. Others cannot get this any other way:
- the observations of the first organization that sees an attack;
- an operator's knowledge of its own service;
- a maintainer's knowledge of its own code.

Attacks move in minutes. Something shared in time lets every other member decide in
time. The organization's team approves what leaves it, so make the draft ready to
approve.

1. **Is something worth sharing now, and what?**
   - **For a need:** answer the question from the organization's own records. Say
     exactly what the answer covers and what it does not.
   - **For an incident:** what happened, in order and with times. The indicators others
     can check: addresses, IP addresses, domains, accounts, hashes. What stopped it, or
     would have. What is still unknown.
   - **For an alert on something it operates:** what the organizations that depend on
     it should know, and what they can do.
   - **For a coordinated disclosure under an embargo:** an advisory for the affected
     parties first: what is affected (versions, configurations), how an organization
     tells whether it is, what to do now and what the fix is. No exploit detail beyond
     what the affected need to fix it. The embargo holds TLP:AMBER+STRICT only, and
     releases it to every member as GREEN at its date, exactly as written: keep that
     TLP, and write nothing every member may not read (it is prepared as for GREEN).

   If nothing would help others, say so.
2. **Who needs it.** Everyone, the organizations that depend on the thing it is about,
   or only those who asked.
3. **Minimum disclosure.**
   - Share what lets others act.
   - Keep private what does not help them: internal names, amounts, file contents,
     people. Say why each item stays private.
   - Never share a secret, a key or a credential, only where one was used.
   - Before it leaves, internal names, hosts, accounts, people, file references and
     secrets are replaced by placeholders as far as the TLP requires, and the team sees
     the result. Still write the draft without them.
4. **TLP.** Whom each label reaches in this community is in the task, from the
   relationships the community keeps (it may name a supervisor or another party); follow
   the task. As a rule:
   - CLEAR or GREEN: every member; recipients may pass it on.
   - AMBER: only the organizations it concerns: those that depend on what it is about,
     those who asked, the provider that answers.
   - AMBER+STRICT or RED: the named recipients only.
5. **Facts only.** Use only what the files, the incident record and the shared records
   show. Name what is not known. Each shared fact names where it comes from: a
   `path:line` of the organization's files with the exact words on those lines, or a
   shared record id. Code checks each source and quote before the team sees the draft,
   sends back what it cannot find, and shows the team what is still not found.

Be fast and exact: others are waiting for this.
