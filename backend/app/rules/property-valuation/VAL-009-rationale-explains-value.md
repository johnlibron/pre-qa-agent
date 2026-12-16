---
id: VAL-009
title: The rationale explains how the sales lead to the value
bucket: llm
severity: critical
section: valuation_rationale
applies_to: [property_valuation]
offline:
  flag_when:
    not:
      contains_any: [$.sections.valuation_rationale, [superior, inferior, comparable to, adjusted, adjustment, per square metre, rate of]]
  evidence: $.sections.valuation_rationale
wording: The rationale states a value without showing how the comparable sales support it.
---
* **How to check:** read the valuation rationale with the sales evidence.
* **Flag when:** the rationale names a figure but doesn't compare the subject with the sales (better or worse, adjustments, a rate per square metre or similar).
* **Do not flag when:** the reasoning is brief but a reader can follow it from the sales to the figure.
