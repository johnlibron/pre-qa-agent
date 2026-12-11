---
id: INC-001
title: Reported within one day
bucket: code
severity: critical
section: what_happened
applies_to: [incident_report]
when:
  gt:
    - days_between: [$.fields.incident_date, $.fields.reported_date]
    - 1
wording: The incident was reported more than a day after it happened.
---
* **Trigger:** more than one day between the incident and the report.
