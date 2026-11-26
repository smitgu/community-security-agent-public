"""Where existing standards stop, and what Orrery adds: the standards map.

Each row says what a standard says, how Orrery uses it, what it cannot say, and how much
of what Orrery records for that purpose it carries (``fit``). After the existing
standards come the candidate standards: what Orrery records today that no standard
carries yet, each at the size of a standard of its own. ``SHARED_CONTENT`` accounts for
everything Orrery puts into its shared records by one of these rows, and
``map_document`` gives the map as JSON or Markdown for standards discussions.

The map lives with the server, not in ``app/core/risk_triage``: the standards view does not
change what the agents do (the screen uses this module and ``ladder.py``).
"""
from __future__ import annotations

import json

# What each standard says, where the method uses it, and what it cannot say. ``fit`` is how much of what Orrery
# records for that purpose the standard carries: inside, partial, or outside (no standard). ``next`` names the rows
# that carry what the row cannot say, and ``own`` the part that is Orrery's own method rather than a standard's
# business. The rows marked "(candidate)" are what Orrery records today that no standard carries yet, each at the
# size of a standard of its own; for them, ``cannot`` says where the nearest existing standards stop.
STANDARDS_MAP = [
    {"id": "cve", "standard": "CVE / GHSA / OSV", "fit": "inside",
     "says": "a vulnerability exists in these package versions",
     "used": "matched against your lockfiles and manifests; the API it names is searched in your code",
     "cannot": "whether your build uses the vulnerable code path, or what it costs you",
     "next": ["vex", "loss"]},
    {"id": "vex", "standard": "CSAF VEX / CycloneDX VEX", "fit": "partial",
     "says": "a supplier's product is (not) affected by a known vulnerability",
     "used": "supplier statements override a version match; Orrery writes your own VEX for every advisory",
     "cannot": "risks without a CVE: failure patterns, dependencies on other services, loss bounds",
     "next": ["applicability", "loss"]},
    {"id": "sbom", "standard": "CycloneDX SBOM (services, compositions)", "fit": "inside",
     "says": "what you ship, what services you call, where your knowledge is incomplete",
     "used": "parsed as your configuration; 'unknown' compositions become open questions",
     "cannot": "whether the unknown parts are safe, or who could find out",
     "next": ["requirements", "register", "answers"]},
    {"id": "stix", "standard": "STIX 2.1 / TAXII / MISP", "fit": "partial",
     "says": "indicators, attack patterns, actors, sightings and their relations",
     "used": "bundles are ingested as reports; addresses become live IoCs; community requests and findings export as STIX",
     "cannot": "which of these matter to you, and in what order, under your checking budget",
     "next": [], "own": "applicability and priority within your checking budget (ladder rung 6)"},
    {"id": "techniques", "standard": "MITRE AADAPT / ATT&CK / CWE", "fit": "inside",
     "says": "a catalogue of techniques and weaknesses",
     "used": "mapped onto your components across differing names and chains, with quotes from your files",
     "cannot": "whether the precondition holds in your system",
     "next": ["applicability"], "own": "deciding it from your files"},
    {"id": "oscal", "standard": "OSCAL (SSP, Assessment Results)", "fit": "inside",
     "says": "controls, responsibilities and assessment results",
     "used": "your controls are recorded with their evidence; verification results can be expressed as assessment results",
     "cannot": "the state of a dependency you do not operate",
     "next": ["requirements", "answers", "register"]},
    {"id": "attestation", "standard": "in-toto / SLSA / Sigstore / SCITT", "fit": "partial",
     "says": "who attested what, about which artifact, and that it was not altered",
     "used": "a verification result is exported as an in-toto statement (unsigned in this demo)",
     "cannot": "decide which attestation answers which organization's open question",
     "next": ["answers"]},
    {"id": "cacao", "standard": "CACAO 2.0", "fit": "inside",
     "says": "a course of action: steps, who executes each (agents), where (targets), the commands",
     "used": "your response controls and every incident plan export as CACAO playbooks, step by step with agent, target and command",
     "cannot": "which of your controls a live event calls for, in which order, or whether a step can run today (Orrery lists "
               "the hosts, accounts and credentials no file names)",
     "next": [], "own": "choosing and ordering your controls for a live event, and checking each step can run (the first line)"},
    {"id": "incident", "standard": "STIX 2.1 incident / sighting", "fit": "partial",
     "says": "that something was observed, where, and what it relates to",
     "used": "a live chain alert or a shared record opens an incident with its evidence",
     "cannot": "whether it touches your components now, and what you should execute in the next minutes",
     "next": [], "own": "matching a live event to your components and controls (the first line)"},
    {"id": "prov", "standard": "W3C PROV (provenance graph)", "fit": "inside",
     "says": "entities, activities and agents, and how each was derived from or used another",
     "used": "the shared records and their relations; each organization's private graph of components, dependencies, "
             "controls, accounts and systems, with the evidence of every edge",
     "cannot": "who may see which node: access is per graph, so restricted facts stay out of the shared graph",
     "next": ["distribution", "answers"]},
    {"id": "tlp", "standard": "TLP 2.0 / IEP", "fit": "partial", "says": "how far a whole document may travel",
     "used": "labels on uploads, needs and results determine which members receive each record",
     "cannot": "per-fact need to know: TLP labels a document, not which fact answers which question. Orrery records, per "
               "fact, the part of the question it answers and keeps the rest private (candidates below: question-bound "
               "answers, relationship-scoped distribution)",
     "next": ["answers", "distribution"]},
    # ------------------------------------------------------------ candidates: no standard carries these yet
    {"id": "requirements", "standard": "(candidate) Information requirements and their shared need", "fit": "outside",
     "says": "what an organization needs to know about a dependency, disclosed without its private details, and how many "
             "organizations hold the same requirement",
     "used": "your open questions become disclosed requirements (target, question, the evidence that would settle it, TLP); "
             "requirements about one target merge, and the providers that could answer see how many institutions and "
             "supervisors are behind each",
     "cannot": "no standard carries a requirement for information: STIX has no object for it (Orrery exports a Note with "
               "x_orrery_* properties), and priority intelligence requirements are doctrine, not a record"},
    {"id": "answers", "standard": "(candidate) Question-bound answers with selective disclosure", "fit": "partial",
     "says": "which requirement, and which part of it, an answer settles; per fact, what is disclosed and what is kept "
             "private, with commitments (path + SHA-256) to the evidence that is not disclosed",
     "used": "verifiers' results and members' reports record, per disclosed fact, the question it answers; the private files "
             "they rest on are published as SHA-256 commitments only, so a later disclosure can be checked against them",
     "cannot": "the verification result itself has standard forms (in-toto statement, SCITT receipt, OSCAL assessment "
               "result), and STIX granular markings label single properties; none binds an answer to the question it "
               "settles or records, per fact, what is disclosed and what is withheld"},
    {"id": "loss", "standard": "(candidate) Loss exposure through a dependency, and loss bounds with their basis",
     "fit": "outside",
     "says": "what an organization can lose through a dependency it does not operate, and a bound on that loss with its "
             "method, its inputs, who computed it and until when it holds",
     "used": "chokepoints carry your exposure through each dependency, from your files and with its support; a verifier's "
             "bound is shared with its method, inputs and validity, and a bound with no basis is shown as missing",
     "cannot": "CVSS rates impact on a qualitative scale and CSAF's impact note is free text; Open FAIR analyses loss "
               "magnitude within one organization but defines no record another party can publish"},
    {"id": "applicability", "standard": "(candidate) Applicability statements for risks without a CVE", "fit": "partial",
     "says": "whether a failure pattern, a technique or a dependency on another service applies to a system: status and "
             "justification as in VEX, keyed to the pattern, technique or dependency instead of a vulnerability id",
     "used": "Orrery states applicability (confirmed, assumed, ruled out, insufficient) for techniques, incident classes "
             "and service dependencies, each with the evidence it rests on",
     "cannot": "VEX's statuses and justifications fit, but a VEX statement is keyed to a vulnerability in a product; a "
               "technique, a failure pattern or a dependency on a service has no place in it"},
    {"id": "distribution", "standard": "(candidate) Relationship-scoped distribution", "fit": "partial",
     "says": "an audience defined by its relationship to the subject (the organizations that depend on a target, the "
             "members who asked a question), resolved when the record is shared",
     "used": "a report about a target reaches the organizations that depend on it, and a restricted result its verifier and "
             "those who asked; these and the relationships a deployment's administrator adds (supervisor of, an audit "
             "engagement, an embargo that releases a record at its date) are records of the deployment, each use logged "
             "and receipts acknowledged where one asks for it; the publisher learns how many it reached, never who",
     "cannot": "TLP 2.0 and IEP say how far a document may travel from its recipient (its organization, its clients, its "
               "community); neither can name an audience by its relationship to the subject"},
    {"id": "register", "standard": "(candidate) Verifier and responder capability register", "fit": "outside",
     "says": "who operates, maintains or can verify what, which questions they can answer about it, with which methods, "
             "and whose answers the community counts as verified for which targets, since when and on what basis, and "
             "whether each result is its provider's own declaration about what it operates or maintains (first party, "
             "ISO/IEC 17000)",
     "used": "each organization's profile and each verifier's entry list targets, packages and methods; a disclosed "
             "requirement reaches the parties whose entry covers its target, and only they may answer it; the trusted "
             "verifier list the deployment's operator keeps says whose results count as verified, and each result "
             "carries its verdict from the moment it is published",
     "cannot": "security.txt (RFC 9116) names where to report, and CSAF provider metadata where advisories are published; "
               "neither says who can answer which question about which dependency, or how"},
]
ROWS = {r["id"]: r for r in STANDARDS_MAP}


def is_candidate(row: dict) -> bool:
    return row["standard"].startswith("(candidate)")


# What Orrery puts into its shared records (app/server/orrery/commons.py: one record per source document, with its
# items), by the row above that accounts for it: each kind of item, each field an item carries, each field Orrery adds
# to an item (``stats``), the record's own fields and the relations between items. tests/test_standards_map.py fails
# when shared content appears that no row accounts for, so it cannot be shared without appearing in the list.
SHARED_CONTENT = {
    # kinds of shared items
    "item:advisory": "cve", "item:vex": "vex", "item:report": "stix", "item:ioc": "stix", "item:actor": "stix",
    "item:technique": "techniques", "item:incident": "incident", "item:incident-class": "incident",
    "item:finding": "attestation", "item:need": "requirements", "item:verifier": "register",
    "item:sbom": "sbom", "item:playbook": "cacao",
    # an item's fields beyond its id, title, summary, date and severity
    "field:provenance": "prov", "field:related": "prov", "field:packages": "cve", "field:modules": "cve",
    "field:conditions": "cve", "field:impact": "cve", "field:remedy": "cve", "field:targets": "stix",
    "field:addresses": "stix", "field:actors": "stix", "field:techniques": "techniques", "field:loss_usd": "incident",
    # what the parsers keep from a standard document or dataset
    "stats:aliases": "cve", "stats:modified": "cve", "stats:exploit_refs": "cve", "stats:withdrawn": "cve",
    "stats:cwe": "techniques", "stats:vuln": "vex", "stats:statements": "vex", "stats:format": "vex",
    "stats:stix_types": "stix", "stats:attributions": "stix", "stats:count": "incident", "stats:recent": "incident",
    "stats:recentLoss": "incident", "stats:classification": "incident", "stats:chain": "incident",
    "stats:targetType": "incident", "stats:bridge": "incident", "stats:technique": "techniques",
    "stats:services": "sbom", "stats:playbook_types": "cacao", "stats:steps": "cacao", "stats:vulnerabilities": "cve",
    # a notice's own fields (JVN's RSS: its identifier, CVSS scores, the products' CPE, other references)
    "stats:identifier": "cve", "stats:cvss": "cve", "stats:cpe": "cve", "stats:references": "cve",
    # an ATT&CK technique's platforms, its parent technique and the ATT&CK specification it was written in
    "stats:platforms": "techniques", "stats:subtechnique_of": "techniques", "stats:attack_spec": "techniques",
    # typed indicators (STIX indicator patterns), and how an uploaded item maps onto a standard (parsed or classified)
    "stats:indicators": "stix", "stats:standard": "prov",
    # what Orrery adds that comes from no standard
    "stats:need": "requirements", "stats:status": "requirements", "stats:question_type": "requirements",
    "stats:evidence_needed": "requirements", "stats:institutions": "requirements", "stats:supervisors": "requirements",
    "stats:finding": "answers", "stats:request": "answers", "stats:disclosure": "answers",
    "stats:result": "attestation", "stats:evidence": "attestation",
    "stats:verifier": "register", "stats:methods": "register", "stats:modules": "register",
    "stats:trusted": "register", "stats:verified": "register", "stats:verification": "register",
    "stats:unverified_results": "answers", "stats:partly": "answers",
    "stats:bound": "loss", "stats:audience_ids": "distribution", "stats:publisher_org": "prov",
    "stats:withdrawal": "answers", "stats:supersedes": "answers",
    "stats:embargo": "distribution",
    "stats:report_kind": "incident",
    # the record around the items, and the relations between items
    "record:publisher": "prov", "record:source": "prov", "record:links": "prov", "record:tlp": "tlp",
    "record:audience": "distribution", "record:decision": "distribution",
    "edge:DERIVED:attributed_to": "stix", "edge:DERIVED:related": "prov", "edge:VERIFIED_BY:answered_by": "answers",
}

FIT_MEANING = {"inside": "the standard carries what Orrery records for this purpose",
               "partial": "the standard carries part of it; the rest needs an extension or another row",
               "outside": "no standard carries it yet"}


def _cell(s: str) -> str:
    return " ".join(str(s).split()).replace("|", "\\|")


def map_document(fmt: str = "json") -> str:
    """The standards map for standards discussions, as JSON or Markdown: one source (STANDARDS_MAP), two forms."""
    names = lambda ids: [ROWS[i]["standard"] for i in ids]
    rows = [{**r, "candidate": is_candidate(r), **({"next_names": names(r["next"])} if "next" in r else {})}
            for r in STANDARDS_MAP]
    if fmt == "json":
        return json.dumps({"title": "Where existing standards stop, and what Orrery adds", "fit": FIT_MEANING,
                           "rows": rows, "shared_content": SHARED_CONTENT}, indent=2, ensure_ascii=False)
    if fmt not in ("md", "markdown"):
        raise ValueError(f"unknown format {fmt!r}: json or md")
    out = ["# Where existing standards stop, and what Orrery adds", "",
           "Every standard below is read or written by Orrery and used as it is. The candidates after them are what Orrery "
           "records today that no standard carries yet, each at the size of a standard of its own.", "",
           "Fit: " + "; ".join(f"**{k}**: {v}" for k, v in FIT_MEANING.items()) + ".", "",
           "## Existing standards", "",
           "| Standard | Fit | What it says | How Orrery uses it | What it cannot say | Carried by | Orrery's own |",
           "|---|---|---|---|---|---|---|"]
    for r in rows:
        if not r["candidate"]:
            out.append("| " + " | ".join(_cell(x) for x in (r["standard"], r["fit"], r["says"], r["used"], r["cannot"],
                                                         "; ".join(r.get("next_names") or []) or "—", r.get("own") or "—")) + " |")
    out += ["", "## Candidate standards", "",
            "| Candidate | Fit | What it would say | How Orrery does it today | Where existing standards stop |",
            "|---|---|---|---|---|"]
    for r in rows:
        if r["candidate"]:
            out.append("| " + " | ".join(_cell(x) for x in (r["standard"].removeprefix("(candidate) "), r["fit"], r["says"],
                                                         r["used"], r["cannot"])) + " |")
    out += ["", "## What Orrery shares, and the row that accounts for it", ""]
    for rid in ROWS:
        keys = [k for k, v in SHARED_CONTENT.items() if v == rid]
        if keys:
            out.append(f"- **{ROWS[rid]['standard']}**: " + ", ".join(f"`{k}`" for k in keys))
    return "\n".join(out) + "\n"
