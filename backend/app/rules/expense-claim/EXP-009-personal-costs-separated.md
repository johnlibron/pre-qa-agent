---
id: EXP-009
title: Personal costs are kept out of the claim
bucket: llm
severity: critical
section: expense_notes
applies_to: [expense_claim]
offline:
  flag_when:
    and:
      - contains_any: [$.sections.expense_notes, [personal, family, partner, weekend, extended my stay, extra night]]
      - not:
          contains_any: [$.sections.expense_notes, [excluded, paid personally, not claimed, deducted, at my own cost]]
  evidence:
    regex: [$.sections.expense_notes, "([^.]*(?:personal|family|partner|weekend|extended my stay|extra night)[^.]*\\.)"]
wording: The notes mention a personal element of the trip without saying it was left out of the claim.
---
* **Trigger:** the notes or itinerary mention something personal: a partner or family travelling, extra nights, a weekend stay.
* **Flag when:** the report doesn't say that cost was excluded, deducted or paid personally.
* **Do not flag when:** the personal part is clearly separated, for example "the Saturday night was paid personally".
