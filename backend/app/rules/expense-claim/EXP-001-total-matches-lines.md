---
id: EXP-001
title: The claimed total equals the sum of the lines
bucket: code
severity: critical
section: summary
applies_to: [expense_claim]
when:
  gt:
    - abs:
        sub:
          - sum: [$.fields.lines, amount]
          - $.fields.total_claimed
    - 0.01
wording: The total claimed doesn't equal the sum of the expense lines.
---
* **Trigger:** the total at the top of the claim differs from the sum of the line amounts by more than a cent.
