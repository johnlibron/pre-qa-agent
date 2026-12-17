---
id: HM-001
title: At least one comparable sold in the 3 months before the valuation
bucket: code
severity: warning
section: sales_evidence
applies_to: [property_valuation]
clients: [harbour-mutual]
when:
  and:
    - $.fields.comparables
    - not:
        any:
          - $.fields.comparables
          - and:
              - lte: ["@.sale_date", $.fields.valuation_date]
              - lte:
                  - days_between: ["@.sale_date", $.fields.valuation_date]
                  - 92
wording: None of the comparable sales is from the 3 months before the valuation, which this client requires.
---
* **Trigger:** comparables are listed, and none was sold in the 92 days up to the valuation date. A sale after the valuation, or one with no date, doesn't count. With no comparables at all, VAL-002 flags instead.
* A client's own rule: Harbour Mutual (a made-up lender) asks for recent evidence on every valuation, stricter than the 12 months VAL-003 allows everyone. It applies only to reports whose `client` is `harbour-mutual`.
