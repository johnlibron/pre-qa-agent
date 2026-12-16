# Writing rules

One Markdown file per check. Put files for one kind of report in a folder (a *pack*). The service
loads every `*.md` under the rules folder at start-up and refuses to start if one is malformed,
naming the file.

```markdown
---
id: EXP-002                 # 2-6 capitals, a dash, three digits; unique across all packs
title: Every line over $75 has a receipt
bucket: code                # code | text | llm
severity: critical          # critical | warning
section: expense_notes      # the report section the finding points at (its page in the preview)
applies_to: [expense_claim] # report types
tags: [public-sector]       # optional: only reports carrying one of these tags
requires: [receipts]        # optional: attachments the rule needs; missing = "could not run"
disabled: false             # optional: keep the rule in the pack without running it
when: ...                   # code and text rules: flagged when this expression is true
wording: A line over $75 has no receipt.   # the card text when flagged
---
The check in your own words. The model reads this for llm rules; people read it for all of them.
```

## The three buckets

| Bucket | Decided by | Use it when |
|---|---|---|
| `code` | the expression in `when` | the check reads fields: amounts, dates, counts, who signed |
| `text` | `when`, with at least one `ask` | part of the check is a yes/no question about free text |
| `llm` | the model, reading the body | the check needs a reviewer's reading of the report |

Prefer the cheapest bucket that can decide the rule. An `llm` rule may add:

* `value_check: {label, path, tolerance}`: the body asks the model to record a figure under
  `label`; code compares it with `path` and settles the verdict. The model reads, code decides.
* `offline: {flag_when, evidence, values}`: an expression approximation used only when no model
  is configured, so the demo runs without an API key.

## Expressions

Paths start with `$.` (the report: `$.fields.…`, `$.sections.<id>`, `$.attachments.<name>`,
`$.type`, `$.tags`) or `@.` (the current item inside `any`/`all`). Operators are one-key objects:

`and` `or` `not` · `present` `absent` · `eq` `ne` `gt` `gte` `lt` `lte` `in` ·
`add` `sub` `mul` `abs` · `len` `sum` `min` `max` · `days_between` · `any` `all` ·
`contains_any` `regex` · `ask`

`app/expr.py` documents each one.
