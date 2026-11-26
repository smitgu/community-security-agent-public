# Lumbrook Payouts: rails, recalls and support (extract)

Lumbrook Payouts Ltd (fictional). Version 2026.07. Applies to tenants whose sponsor bank is
Harrowgate Bank (fictional).

## 1. Rails

| Rail | Submission | Finality |
|---|---|---|
| Instant | Submitted to Harrowgate's instant payment service within 60 seconds of release, 24/7 | Final when submitted |
| Standard | Included in Harrowgate bank files at 06:30, 10:30 and 14:30 UTC, Monday to Friday except UK bank holidays. An item released after Friday's 14:30 file, or at a weekend, goes in Monday's 06:30 file | Settles on the value date |
| Stablecoin | Lumbrook does not move funds. The item is set to `released` and handed to your webhook; your system sends the funds and confirms the item | Decided by your system and the chain |

## 2. Stopping and recalling, by item state

| State | Rail | What is possible | Who |
|---|---|---|---|
| `queued` | any | Organisation release hold; pause or cancel the batch | Operator (hold); Approver (pause, cancel) |
| `released`, not yet submitted | standard | Recall: Payouts → item → **Recall**, or `POST /v2/items/{id}/recall` (`releases:manage`). Takes effect at once; funds return to the tenant balance | Operator, Admin |
| `submitted` | standard | Recall request through Support P1, until 16:00 UTC on the value date. Harrowgate may not succeed | Registered Admin contact |
| `submitted` | instant | Lumbrook cannot recall or reverse it. Funds recovery request only (section 3) | Operator, Admin, or Support P1 |
| `released` | stablecoin | Lumbrook cannot stop it; the funds move only when your system sends them | Your system |

## 3. Funds recovery request (instant payments)

- File from the console: Payouts → item → **Report fraud** (Operator, Admin), one or many
  items at a time; or through Support P1.
- Lumbrook forwards the request to Harrowgate's fraud desk (24/7) within 30 minutes.
  Harrowgate asks the beneficiary bank to return the funds. Return depends on the beneficiary
  bank acting before the funds leave the account, and is not guaranteed. Requests filed soon
  after payment have the best chance, because receiving accounts are often emptied quickly.
- The request carries the item ID and the beneficiary's bank details as at payment. If the
  beneficiary has been deleted, the request cannot be filed.

## 4. Support

| Priority | Channel | First response | Conditions |
|---|---|---|---|
| P1 "Payments at risk" | Phone +44 20 7946 0731, 24/7 | 30 minutes Monday to Friday 07:00 to 19:00 UK time; 45 minutes at other times | Caller must be a registered Admin contact and quote the tenant support PIN |
| P2 | `support@lumbrook.example` or the support portal | 4 business hours | Any console user |

**What Support can do on a P1:**

- **Tenant freeze:** blocks every API key and every release for the tenant; the console stays
  readable. Lifted only on a written request from a registered Admin contact.
- Recall requests for submitted standard items; funds recovery requests.

Support does not cancel batches, change approval rules or suspend individual keys for you:
these are actions in your console.

Status page: `https://status.lumbrook.example`.
