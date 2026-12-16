---
id: VAL-002
title: At least three comparable sales support the value
bucket: code
severity: critical
section: sales_evidence
applies_to: [property_valuation]
when:
  lt:
    - len: $.fields.comparables
    - 3
wording: Fewer than three comparable sales are listed.
---
* **Trigger:** the report lists fewer than three comparable sales.
