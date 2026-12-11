---
id: INC-008
title: The narrative matches the severity rating
bucket: llm
severity: critical
section: what_happened
applies_to: [incident_report]
offline:
  flag_when:
    and:
      - in: [$.fields.severity, [Low, Medium]]
      - contains_any: [$.sections.what_happened, [fracture, broken, hospital, ambulance, unconscious, surgery]]
  evidence:
    regex: [$.sections.what_happened, "([^.]*(?:fracture|broken|hospital|ambulance|unconscious|surgery)[^.]*\\.)"]
wording: The narrative describes a more serious outcome than the severity rating.
---
* **How to check:** read What happened and compare the outcome with the severity field.
* **Flag when:** the narrative describes hospital treatment, a fracture, loss of consciousness or similar while the severity is Low or Medium.
