# Compliance policy: holds, freezes, returns and reporting

Tessaly Exchange, Compliance. Version 3.3, approved by the Board Risk Committee on 2026-09-10.
Sections 3 and 5 take effect with ledger console 4.8 (2026-09-15).
Owner: Compliance Officer (MLRO). Applies to everyone with ledger console access.

## 1. Purpose and scope

How Tessaly acts when it receives funds that are, or may be, the proceeds of theft, fraud or
sanctions evasion, including funds stolen from a third party (another exchange, a protocol, a
person) and deposited by Tessaly customers.

## 2. Roles

- **Compliance Officer (MLRO) and Deputy MLRO**: decide holds, freezes, releases and returns;
  file reports to authorities.
- **Compliance analysts**: investigate; initiate holds and freezes in the console.
- **Operations on-call**: interim protective measures (section 3).
- **Treasury**: carries out approved returns and payout recalls.
- **General Counsel (Legal)**: co-approves any return; handles requests from law enforcement.

## 3. Interim protective measures (Operations)

When there are reasonable grounds to suspect that funds received by Tessaly derive from theft,
fraud or sanctions evasion (for example a public report by the victim, a community report or a
screening hit), the operations on-call may, without prior compliance approval:

a) lock withdrawals on the receiving accounts;
b) cancel pending withdrawals and payouts of those accounts with reason code INC-HOLD;
c) add the source addresses to the local deny list with reason INCIDENT;
d) pause crediting on a chain, or send deposits that are not yet credited to manual review.

Operations must not place compliance holds, freeze accounts, return or reject funds, close
accounts, or alter ledger records.

Interim measures are reported to the compliance on-call by page as soon as they are applied, and
no later than one hour after. They are temporary (expiry: see the ledger console guide).
Compliance replaces them with holds or freezes, or releases them.

## 4. Holds and freezes (Compliance)

- **Compliance hold**: a specific amount and asset on an account. A compliance analyst initiates,
  the Compliance Officer or Deputy approves (four eyes).
- **Account freeze**: all activity on the account. Same approval. Used when the account itself
  appears to be controlled by the suspected wrongdoer, or when holds cannot cover the amount.
- Holds cover the suspected amount at the value received. Where the funds have been exchanged
  for other assets, the proceeds are held.
- Each hold or freeze is reviewed within 5 business days and then every 30 days.

## 5. No tipping off

Staff must not tell a customer, or anyone outside Tessaly other than the authorities and as
allowed in section 8, that funds are held, that an investigation is under way, or that a report
has been or may be made.

- Withdrawals and payouts cancelled as an interim measure or on compliance instruction are
  cancelled with reason code INC-HOLD, which sends the customer no notice.
- Cancellation notices that mention a risk review are not to be used in these cases.
- Customer enquiries about held funds or unavailable withdrawals go to Compliance through the
  support macro COMP-ROUTE. Support gives no reason.

## 6. Returns and rejections

6.1 Tessaly does not reject, bounce or return deposits suspected to derive from theft to the
address they came from, or to any address the sender names. The address that sent stolen funds
is not their owner.

6.2 Held funds are released only to the rightful owner as established by a court order, an
instruction from a competent authority, or a verified claim by the victim, and only with the
approval of both the Compliance Officer and the General Counsel. Addresses announced in public
(for example by a protocol on social media) are not verified for this purpose until Legal has
confirmed them through a direct channel.

6.3 The console function Return to sender is for mistaken deposits (unsupported assets, wrong
network) only.

## 7. Accounts under review

Accounts with interim measures, holds or freezes are not closed or offboarded until the
Compliance Officer decides. Closing an account pays out its remaining balances.

## 8. Reporting and cooperation

- **Internal**: the operations on-call records the facts in the incident ticket and pages the
  compliance on-call (section 3).
- **Suspicious transaction report** to the Financial Intelligence Unit: filed by the Compliance
  Officer without delay; for funds linked to a publicly reported theft, no later than 24 hours
  after the first interim measure or hold.
- **Regulator**: the Compliance Officer notifies Tessaly's supervisory contact within 3 business
  days when Tessaly holds more than USD 1,000,000 linked to one incident.
- **Victim and other institutions**: information about addresses and transactions may be shared
  through the security community channel, observing TLP, by Compliance or the incident
  commander. Customer identities are disclosed only to authorities.
- **Law enforcement** requests go to Legal.

## 9. Evidence

Records related to the funds or the accounts are never deleted or altered. Within 24 hours,
Compliance or the incident commander copies to the evidence store
(evidence.tessaly.internal/incidents/<INC>/, write-once):

- deposit, withdrawal and payout records with transaction hashes, and the ledger entries;
- the screening decisions for the deposits (the crediting database keeps them 14 days);
- the ledger console audit log for the accounts (kept 90 days);
- KYC file, login, IP and device history (the support system keeps 180 days);
- copies of the public and community reports relied on.
