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
clients: [harbour-mutual]   # optional: only reports for these clients (the report's `client`; lower case, hyphens)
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
`$.photos`, `$.type`, `$.tags`) or `@.` (the current item inside `any`/`all`). Operators are one-key objects:

`and` `or` `not` · `present` `absent` · `eq` `ne` `gt` `gte` `lt` `lte` `in` ·
`add` `sub` `mul` `abs` · `len` `sum` `min` `max` · `days_between` · `any` `all` ·
`contains_any` `regex` · `ask`

`app/expr.py` documents each one.

An `ask` takes `text` (a path), `question` (shown on the card), `statement` (the claim the ML
classifier tests the text against: write it as what the text would say if the answer were yes)
and `phrases` (the fallback matcher's evidence). A rule flagged through `any` names the items that
tripped it on its card.

`requires` lists attachment names, or `photos` for a rule that reads photo date stamps (it runs
once a stamp has been read by OCR).

## Adding rules from the web app

The Rules page has a **New rule** button. The form has the same fields as the frontmatter above,
a starting template for each bucket, and **Try it**, which runs the draft against one report and
shows the card it would produce, without saving anything.

**Save rule** validates the rule exactly as a file is validated at start-up. A rule that fails is
refused with the reason and nothing is written. A rule that passes is written as a Markdown file to
the working copy, `RULE_DRAFTS_DIR/<pack>/<ID>-<slug>.md` (`backend/data/rules-drafts` by default;
in Docker it sits in the data volume), as a draft. It runs only once a release makes it live:
**Publish release** runs the gate on the working copy, and if it passes, copies it to
`CUSTOM_RULES_DIR`, which analysis reads. Every release is kept and can be rolled back to
(`docs/LIFECYCLE.md`, section 18). Rules you add are marked *yours* and can be edited or deleted. Bundled rules are read-only, but **Copy to a new rule** starts a form from any of them.

The API behind it:

| Method and path | What it does |
|---|---|
| `POST /rules` | create a rule (409 if the id is taken, 422 with the reason if invalid) |
| `POST /rules/try` | run a draft against one report; saves nothing |
| `PUT /rules/{id}` | change one of your rules (403 for a bundled rule) |
| `DELETE /rules/{id}` | delete one of your rules |
| `GET /rules?view=draft`, `GET /rules/{id}?view=draft` | the working copy, each rule with its change (added, changed, deleted or live) |
| `GET /releases` | every release, the live one and the unreleased changes |
| `POST /releases/check` | run the gate on the working copy without releasing |
| `POST /releases` | run the gate and, if it passes, make the working copy live |
| `POST /releases/{id}/rollback` | make an earlier release's rules live again (409 with unreleased changes, or when it is already live) |
| `DELETE /releases/pending` | discard the unreleased changes |
