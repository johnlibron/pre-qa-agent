---
id: INC-003
title: Every corrective action has an owner and a due date
bucket: code
severity: critical
section: corrective_actions
applies_to: [incident_report]
when:
  any:
    - $.fields.corrective_actions
    - or:
        - absent: "@.owner"
        - absent: "@.due"
wording: A corrective action has no owner or no due date.
---
* **Trigger:** any corrective action missing an owner or a due date.
