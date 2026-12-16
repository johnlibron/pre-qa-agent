---
id: EXP-011
title: The receipts add up to the amount claimed
bucket: llm
severity: critical
section: summary
applies_to: [expense_claim]
requires: [receipts]
value_check:
  label: Receipts total
  path: $.fields.total_claimed
  tolerance: 1
offline:
  values:
    Receipts total:
      regex: [$.attachments.receipts, "receipts total:?\\s*\\$?([\\d,]+(?:\\.\\d+)?)"]
wording: The receipts don't add up to the amount claimed.
---
* **Needs:** the receipts attachment.
* **How to check:** add up the amounts on the receipts and record the sum with the label "Receipts total".
* Code compares that figure with the total claimed, to within a dollar: the model only reads it.
