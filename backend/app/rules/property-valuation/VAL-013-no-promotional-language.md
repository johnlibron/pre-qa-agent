---
id: VAL-013
title: The report is impartial, with no sales talk or price forecasts
bucket: llm
severity: warning
section: property_details
applies_to: [property_valuation]
offline:
  flag_when:
    or:
      - contains_any: [$.sections.summary, [stunning, must-see, dream home, won't last, guaranteed, will only go up, can't lose]]
      - contains_any: [$.sections.property_details, [stunning, must-see, dream home, won't last, guaranteed, will only go up, can't lose]]
  evidence:
    regex: [$.sections.property_details, "([^.]*(?:stunning|must-see|dream home|won't last|guaranteed|will only go up|can't lose)[^.]*\\.)"]
wording: The report uses selling language or forecasts prices, which an impartial valuation shouldn't.
---
* **How to check:** read the summary and property details as a lender would.
* **Flag when:** the text sells the property ("stunning", "must-see", "won't last") or promises future prices ("values will only go up", "guaranteed growth").
* **Do not flag when:** the words describe condition or features plainly, even favourably ("well kept", "renovated kitchen").
