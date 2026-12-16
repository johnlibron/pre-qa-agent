---
id: INC-009
title: Corrective actions address the root cause
bucket: llm
severity: critical
section: corrective_actions
applies_to: [incident_report]
offline:
  flag_when:
    and:
      - contains_any: [$.sections.root_cause, [guard, maintenance, equipment, lighting]]
      - not:
          contains_any: [$.sections.corrective_actions, [guard, maintenance, repair, replace, inspect, lighting]]
  evidence:
    regex: [$.sections.corrective_actions, "^([^.]*\\.)"]
wording: The corrective actions don't address the root cause the report identifies.
---
* **How to check:** read the Root cause, then the Corrective actions.
* **Flag when:** the actions only retrain or remind people while the root cause names equipment, maintenance or the workplace itself.
