---
id: INC-005
title: Corrective actions are due within 90 days
bucket: code
severity: warning
section: corrective_actions
applies_to: [incident_report]
when:
  any:
    - $.fields.corrective_actions
    - gt:
        - days_between: [$.fields.reported_date, "@.due"]
        - 90
wording: A corrective action is due more than 90 days after the report.
---
* **Trigger:** any action due more than 90 days after the report date.
