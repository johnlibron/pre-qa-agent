---
id: VAL-001
title: The property was inspected on or before the valuation date
bucket: code
severity: critical
section: summary
applies_to: [property_valuation]
when:
  gt: [$.fields.inspection_date, $.fields.valuation_date]
wording: The valuation date is earlier than the inspection, so the value was set before anyone saw the property.
---
* **Trigger:** the inspection date is later than the valuation date.
