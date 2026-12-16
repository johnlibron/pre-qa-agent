---
id: EXP-013
title: "Public sector: hospitality has compliance pre-approval"
bucket: text
severity: critical
section: expense_notes
applies_to: [expense_claim]
tags: [public-sector]
when:
  and:
    - any:
        - $.fields.lines
        - eq: ["@.category", Entertainment]
    - not:
        ask:
          text: $.sections.expense_notes
          question: Do the notes say compliance pre-approved the hospitality?
          statement: The notes say compliance pre-approved the hospitality or recorded it in the gifts register.
          phrases: [compliance, pre-approv, gift register, hospitality register]
wording: Hospitality for a public-sector client is claimed without compliance pre-approval.
---
* **Applies to:** claims tagged `public-sector` only.
* **Flag when:** an Entertainment line is claimed and the notes don't mention compliance pre-approval or the gifts register.
