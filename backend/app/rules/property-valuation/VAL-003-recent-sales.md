---
id: VAL-003
title: Every comparable sold within 12 months of the valuation date
bucket: code
severity: warning
section: sales_evidence
applies_to: [property_valuation]
when:
  any:
    - $.fields.comparables
    - gt:
        - days_between: ["@.sale_date", $.fields.valuation_date]
        - 365
wording: A comparable sale is more than 12 months older than the valuation date.
---
* **Trigger:** any comparable whose sale date is more than 365 days from the valuation date.
* Older sales can still be used, but the report should say why and how they were adjusted.
