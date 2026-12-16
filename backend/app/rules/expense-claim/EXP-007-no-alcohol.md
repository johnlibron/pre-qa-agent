---
id: EXP-007
title: Alcohol isn't claimed
bucket: text
severity: critical
section: expense_notes
applies_to: [expense_claim]
when:
  any:
    - $.fields.lines
    - and:
        - in: ["@.category", [Meals, Entertainment, Other]]
        - ask:
            text: "@.description"
            question: Does the description mention alcohol?
            statement: The description mentions alcohol, such as wine, beer or spirits.
            phrases: [wine, beer, bar tab, alcohol, spirits, cocktail, whisky]
wording: A line appears to include alcohol, which can't be claimed.
---
* **Trigger:** a meal, entertainment or other line whose description mentions alcohol.
