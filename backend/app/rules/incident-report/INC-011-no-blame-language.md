---
id: INC-011
title: The narrative is factual, without blame
bucket: llm
severity: warning
section: what_happened
applies_to: [incident_report]
offline:
  flag_when:
    contains_any: [$.sections.what_happened, [careless, stupid, should have known, lazy, not paying attention, his own fault, her own fault]]
  evidence:
    regex: [$.sections.what_happened, "([^.]*(?:careless|stupid|should have known|lazy|not paying attention|own fault)[^.]*\\.)"]
wording: The narrative uses blaming language instead of describing what happened.
---
* **Flag when:** the narrative judges a person ("careless", "should have known") rather than describing events.
