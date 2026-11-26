# Signing policy (fictional sample)

## Treasury Safe signers

- Five signers: the treasurer, two treasury operations leads, the head of security and the
  chief risk officer. Three must sign.
- Each signer key is generated in the bank's cloud HSM and never leaves it; signers approve
  through a hardware-backed console session.
- The Safe's owners and threshold may change only by a transaction signed by four of five.

## Revocation and rotation

- A signer who leaves, or whose session is suspected compromised, is removed from the Safe
  within 4 hours; the head of security starts the removal.
- HSM keys are rotated once a year at a key ceremony with two witnesses from internal audit.

## Custody policy

- The custody provider enforces our withdrawal allow list and the approval rule in
  `config/limits.yaml`; a change to either needs the head of security and the treasurer.

## Incidents

- Treasury operations page the security office on any unexpected outflow, a held CCTP
  transfer older than 2 hours, or a failed custody policy check.
- The bank reports incidents to its supervisor within 24 hours of detection.
