---
id: VAL-004
title: The market value sits within 10% of the comparable sales range
bucket: code
severity: critical
section: valuation_rationale
applies_to: [property_valuation]
when:
  or:
    - gt:
        - $.fields.market_value
        - mul: [{max: [$.fields.comparables, price]}, 1.1]
    - lt:
        - $.fields.market_value
        - mul: [{min: [$.fields.comparables, price]}, 0.9]
wording: The market value is more than 10% outside the range of the comparable sales.
---
* **Trigger:** the market value is above the highest comparable price plus 10%, or below the lowest minus 10%.
