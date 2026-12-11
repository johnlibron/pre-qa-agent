---
id: EXP-012
title: The summary says who went where, when and why
bucket: llm
severity: warning
section: summary
applies_to: [expense_claim]
offline:
  flag_when:
    lt:
      - len: $.sections.summary
      - 80
  evidence: $.sections.summary
wording: The summary is too thin for an approver to follow without opening the lines.
---
* **Flag when:** a reader of the summary alone couldn't tell who travelled, where, when and for what.
* **Do not flag when:** all four are there, however briefly.
