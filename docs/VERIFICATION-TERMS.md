# Verification terms

The terms Orrery uses for verification and sharing, with their sources.
For the workflow, see [How Orrery decides](HOW-IT-DECIDES.md).

| Term | What it means here | Source |
|---|---|---|
| **Verification** | Confirming that a claim is true, from objective evidence that specified requirements are fulfilled; it can be about what already happened. An organization in any position can verify. A result always says who verified it and in which relation to what it is about (below). | ISO/IEC 17000:2020; ISO/IEC 17029:2019 |
| **First party / declaration** | The organization that operates, maintains or supplies the target issues its own declaration. Orrery records this relation as `first_party` with the verdict. For other verifiers, the verdict records their organization without classifying its independence. | ISO/IEC 17000:2020 |
| **Member** | An organization the deployment admits. A member may disclose needs and publish results or answers. Being a member does not mean it cannot verify. | — |
| **Trusted verifier list** | The deployment's operator's approval, per target, of whose results the community counts, since when and on what basis: its kind (the community's own review of the member, or an external accreditation or certificate with its register and number) and its scope (requirement or standard, object, method, level). The operator acts as the scheme owner. The list is not accreditation; an external accreditation is a register an approval cites as its basis. | ISO/IEC 17067:2013 (scheme owner); ISO/IEC 17011:2017 (accreditation) |
| **Counted** | A result or answer from a provider on the list for its target. Whether it counts is decided on the day it is published and kept with it: a later change of the list does not rewrite it. | — |
| **Information sharing community** | The organizations that share security information with one another under agreed rules: the deployment's members. | ISO/IEC 27010:2015 |
| **TLP** | How far a record may travel from those who receive it, used as published. | FIRST TLP 2.0 |
| **VEX status** | Whether a product is affected by a vulnerability. Orrery exports its own applicability findings as CSAF VEX (`known_affected`, `known_not_affected`, `under_investigation`). | CSAF 2.0 |
| **Coordinated vulnerability disclosure** | The vendor is the provider that operates or maintains the target of a need. The coordinator is the deployment's operator. | ISO/IEC 29147:2018; ISO/IEC 30111:2019 |
| **SSVC** | Orrery's exposure band informs priority in much the same way that impact informs SSVC decision points. Orrery does not compute an SSVC decision. | CISA and CERT/CC SSVC |

## Who asks, who answers, who decides

- Who asks, and why. A member organization that relies on something, and cannot settle a question about it from its
  own records, discloses a need. Its signal says its role, a band for what is at stake, and the TLP it chose. A
  supervisor's or auditor's role is the one the deployment's operator registered. Those asked see the asker's
  name only when the asker signs the need. Disclosing a need contributes to the community’s choices about what
  to verify first.
- Who answers, and in which relation. A member whose profile covers the need can answer from its own records or
  by verifying. A result says
  whether it is that organization's own declaration about what it operates, maintains or supplies (first party).
- Whose answer counts. The deployment's operator's trusted verifier list, per target, with what each approval rests
  on: the community's own review of the member, or an external accreditation or certificate with its register. The
  verdict is kept with the answer.
- What the asker promises and accepts. Asking creates no promise or charge. Orrery counts the first qualifying
  result for the part it covers. The asker has no acceptance step. See step 8 of
  [How Orrery decides](HOW-IT-DECIDES.md).
- Kinds of contribution. Verifying another organization's risk (answering its need, or finding something in what it
  operates, unasked); sharing that an obligation or agreement requires; sharing what one's own risk analysis found
  (disclosing a need among it). Orrery records the kind on each contribution, and the deployment's operator confirms
  it.
- How verification is supported. No answer has a price, and no asker pays for one. Orrery keeps a simulated
  verification fund under a provisional rule, said so wherever it shows: each quarter it is split by kind of
  contribution, then equally among the confirmed contributions of each kind; no need carries a share, the first answer
  gets no more than any other, and another provider on the list may still verify a need already answered
  (HOW-IT-DECIDES.md step 8). The community decides any support beyond the simulated fund outside the app.
- Who decides. The deployment's operator keeps the trusted verifier list and the relationships. The operator
  reviews contributions and closes the fund's quarters on the administration
  screen only, never through an agent's tool. Each organization decides what it asks and what it answers.
