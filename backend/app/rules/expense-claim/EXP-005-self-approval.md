---
id: EXP-005
title: The claimant doesn't approve their own claim
bucket: code
severity: critical
section: declaration
applies_to: [expense_claim]
when:
  eq: [$.fields.approver, $.fields.employee]
wording: The claim is approved by the person who made it.
---
* **Trigger:** the approver is the claimant.
