---
id: INC-006
title: The root cause goes beyond the individual
bucket: text
severity: critical
section: root_cause
applies_to: [incident_report]
when:
  ask:
    text: $.sections.root_cause
    question: Does the root cause stop at the worker's own error?
    statement: The cause was only the worker's own error.
    phrases: [human error, careless, not paying attention, didn't follow, did not follow, failed to check, without checking]
wording: The root cause stops at the person involved and names no system cause.
---
* **Flag when:** the root cause only says the person made a mistake and names nothing about procedures, equipment, training or supervision.
* The classifier answers "Does the root cause stop at the worker's own error?"; a yes flags the rule.
