---
id: INC-004
title: Lost-time injuries aren't rated Low
bucket: code
severity: warning
section: what_happened
applies_to: [incident_report]
when:
  and:
    - gt: [$.fields.lost_time_days, 0]
    - eq: [$.fields.severity, Low]
wording: Work time was lost, but the incident is rated Low.
---
* **Trigger:** one or more lost-time days with a Low severity rating.
