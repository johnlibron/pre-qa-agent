---
id: VAL-010
title: Defects seen at inspection are carried into the risk section
bucket: llm
severity: critical
section: risks
applies_to: [property_valuation]
offline:
  flag_when:
    and:
      - contains_any: [$.sections.property_details, [crack, damp, water damage, mould, subsidence, leak]]
      - contains_any: [$.sections.risks, [no significant, none noted, no risks, nil]]
  evidence:
    regex: [$.sections.property_details, "([^.]*(?:crack|damp|water damage|mould|subsidence|leak)[^.]*\\.)"]
wording: The inspection notes describe a defect that the risk section leaves out.
---
* **How to check:** compare the defects in the property details with the risk section.
* **Flag when:** the details mention structural cracking, damp, water damage, subsidence or similar and the risk section doesn't deal with it.
