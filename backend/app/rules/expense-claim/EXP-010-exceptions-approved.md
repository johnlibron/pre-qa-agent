---
id: EXP-010
title: Policy exceptions name who approved them
bucket: llm
severity: critical
section: expense_notes
applies_to: [expense_claim]
offline:
  flag_when:
    and:
      - contains_any: [$.sections.expense_notes, [upgrade, business class, above the cap, over policy, exceeded]]
      - not:
          contains_any: [$.sections.expense_notes, [approved by, pre-approved, approval from]]
  evidence:
    regex: [$.sections.expense_notes, "([^.]*(?:upgrade|business class|above the cap|over policy|exceeded)[^.]*\\.)"]
wording: The claim goes outside policy and doesn't say who approved the exception.
---
* **Trigger:** the claim describes going outside travel policy: a class upgrade, a hotel above the cap, a late booking penalty.
* **Flag when:** no approver is named for that exception.
