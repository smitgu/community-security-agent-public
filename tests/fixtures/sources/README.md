# Recorded source documents

Documents for the tests of the sources' readers (`tests/test_source_registry.py`). No test fetches anything live. Each
file except `jvndb_new_en.rdf` and `synthetic-advisory.csaf.json` was recorded from its real source on 2026-10-15 and
trimmed, keeping its source's own content; only items were left out to keep the files small. The two exceptions are
synthetic.

| File | Recorded from | Trimmed to | Terms |
|---|---|---|---|
| `jvndb_new_en.rdf` | synthetic; written for these tests in the shape of JVN iPedia's new-entries feed (RSS 1.0 with `mod_sec` fields) | one channel and three invented entries (invented vendors, products, identifiers and CVE numbers) | none: invented for Orrery's tests, no third-party content |
| `enterprise-attack.excerpt.json` | MITRE ATT&CK Enterprise, https://raw.githubusercontent.com/mitre-attack/attack-stix-data/master/enterprise-attack/enterprise-attack.json | its identity, marking and collection (without its contents list), three tactics, four attack patterns (a technique, a sub-technique, a revoked and a deprecated one), two relationships and one intrusion set | © The MITRE Corporation; reproduced and distributed under ATT&CK's terms of use |
| `known_exploited_vulnerabilities.excerpt.json` | CISA KEV, https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json | its header and first three entries | public information from CISA (U.S. Government) |
| `synthetic-advisory.csaf.json` | synthetic; written for these tests in the CSAF 2.0 shape the reader uses (document, product tree, vulnerabilities with product status) | one invented vendor, two invented products, two invented vulnerabilities (one affected and one fixed status each), `example.invalid` addresses | none: invented for Orrery's tests, no third-party content |
| `cisa-advisories.excerpt.xml` | CISA's advisories RSS 2.0, https://www.cisa.gov/cybersecurity-advisories/all.xml | its channel and first three items | public information from CISA (U.S. Government) |
| `cyclonedx-vex.json` | CycloneDX's VEX example, https://raw.githubusercontent.com/CycloneDX/bom-examples/master/VEX/vex.json | whole | CC0-1.0 (CycloneDX bom-examples) |
| `osv-GHSA-c2qf-rxjj-qqgw.json` | OSV, https://api.osv.dev/v1/vulns/GHSA-c2qf-rxjj-qqgw | whole (indented) | GitHub Advisory Database, CC BY 4.0 |
