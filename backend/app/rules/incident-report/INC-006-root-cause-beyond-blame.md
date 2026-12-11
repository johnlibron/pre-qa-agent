---
id: INC-006
title: The root cause goes beyond the individual
bucket: text
severity: critical
section: root_cause
applies_to: [incident_report]
when:
  not:
    ask:
      text: $.sections.root_cause
      question: Does the root cause name a system cause (procedure, equipment, training, design or supervision)?
      phrases: [procedure, training, equipment, guard, maintenance, design, process, supervision, layout, signage, lighting]
wording: The root cause stops at the person involved and names no system cause.
---
* **Flag when:** the root cause only says the person made a mistake and names nothing about procedures, equipment, training or supervision.
