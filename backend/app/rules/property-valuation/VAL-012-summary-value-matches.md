---
id: VAL-012
title: The value in the summary matches the value on file
bucket: llm
severity: critical
section: summary
applies_to: [property_valuation]
value_check:
  label: Value in summary
  path: $.fields.market_value
  tolerance: 0
offline:
  values:
    Value in summary:
      regex: [$.sections.summary, "\\$\\s*([\\d,]+(?:\\.\\d+)?)"]
wording: The value written in the summary differs from the market value on file.
---
* **How to check:** find the value the summary states for the property and record it, as a plain number, with the label "Value in summary".
* Code compares that figure with the market value on file and settles the verdict: the model only reads it.
* A transposed or mistyped figure in the summary is the most common way a report and its data disagree.
