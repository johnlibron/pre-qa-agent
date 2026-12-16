---
id: HM-001
title: At least one comparable sold within 3 months of the valuation
bucket: code
severity: warning
section: sales_evidence
applies_to: [property_valuation]
clients: [harbour-mutual]
when:
  all:
    - $.fields.comparables
    - gt:
        - days_between: ["@.sale_date", $.fields.valuation_date]
        - 92
wording: None of the comparable sales is from the last 3 months, which this client requires.
---
* **Trigger:** every comparable sold more than 92 days from the valuation date.
* A client's own rule: Harbour Mutual (a made-up lender) asks for recent evidence on every valuation, stricter than the 12 months VAL-003 allows everyone. It applies only to reports whose `client` is `harbour-mutual`.
