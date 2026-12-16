---
id: EXP-006
title: Meals stay under the $100 cap
bucket: code
severity: warning
section: expense_notes
applies_to: [expense_claim]
when:
  any:
    - $.fields.lines
    - and:
        - eq: ["@.category", Meals]
        - gt: ["@.amount", 100]
wording: A meal line is over the $100 cap.
---
* **Trigger:** a single Meals line over $100.
* A client meal can go over if the notes explain it; the reviewer will look for that.
