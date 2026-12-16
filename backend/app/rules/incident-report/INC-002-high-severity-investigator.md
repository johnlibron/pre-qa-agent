---
id: INC-002
title: High-severity incidents have an investigator
bucket: code
severity: critical
section: root_cause
applies_to: [incident_report]
when:
  and:
    - eq: [$.fields.severity, High]
    - absent: $.fields.investigator
wording: The incident is rated High, but no investigator is named.
---
* **Trigger:** severity High with no investigator.
