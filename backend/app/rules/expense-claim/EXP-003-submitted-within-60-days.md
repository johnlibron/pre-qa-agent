---
id: EXP-003
title: Submitted within 60 days of the trip
bucket: code
severity: warning
section: declaration
applies_to: [expense_claim]
when:
  gt:
    - days_between: [$.fields.trip_end, $.fields.submitted]
    - 60
wording: The claim was submitted more than 60 days after the trip ended.
---
* **Trigger:** more than 60 days between the end of the trip and submission.
