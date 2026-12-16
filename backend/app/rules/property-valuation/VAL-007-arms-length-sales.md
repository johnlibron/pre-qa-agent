---
id: VAL-007
title: Comparable sales were at arm's length
bucket: text
severity: critical
section: sales_evidence
applies_to: [property_valuation]
when:
  any:
    - $.fields.comparables
    - ask:
        text: "@.notes"
        question: Is the sale described as not at arm's length?
        phrases: [related party, family sale, between relatives, mortgagee, forced sale, distressed, off-market to a director]
wording: A comparable looks like a sale that wasn't at arm's length, so it may not show market value.
---
* **Trigger:** a comparable's notes describe a related-party, family, mortgagee or distressed sale.
