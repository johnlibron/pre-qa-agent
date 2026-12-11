---
id: EXP-002
title: Every line over $75 has a receipt
bucket: code
severity: critical
section: expense_notes
applies_to: [expense_claim]
when:
  any:
    - $.fields.lines
    - and:
        - gt: ["@.amount", 75]
        - ne: ["@.receipt", true]
wording: A line over $75 has no receipt.
---
* **Trigger:** any expense line over $75 without a receipt.
* Policy: receipts are required above $75; below that a description is enough.
