---
id: VAL-011
title: The strata report shows no special levy or major defect
bucket: llm
severity: warning
section: risks
applies_to: [property_valuation]
tags: [strata]
requires: [strata_report]
offline:
  flag_when:
    contains_any: [$.attachments.strata_report, [special levy, defect, litigation, cladding]]
  evidence:
    regex: [$.attachments.strata_report, "([^.\\n]*(?:special levy|defect|litigation|cladding)[^.\\n]*)"]
wording: The strata report mentions a levy, defect or dispute that the valuation doesn't address.
---
* **Needs:** the strata report attachment. Applies only to reports tagged `strata`.
* **Flag when:** the strata report records a special levy, a major building defect or litigation, and the risk section doesn't mention it.
