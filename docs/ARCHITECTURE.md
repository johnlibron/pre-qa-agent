# Architecture

This explains why the design is the way it is. For a step-by-step walk through one report, with the real prompts and outputs, see [`LIFECYCLE.md`](LIFECYCLE.md). To build or extend it, see [`SETUP-FROM-SCRATCH.md`](SETUP-FROM-SCRATCH.md).

## The idea

Most compliance checks on a report are mechanical: totals add up, dates are in order, a field is filled in, a document is attached. A few need a reader's judgement: does the summary contradict the detail, does the narrative blame a person, do the actions fix the cause? Sending the whole report and every rule to an LLM is slow, costs money on each run, and can give different answers on identical input.

So every rule is sorted into the cheapest bucket that can decide it, and the LLM only sees the rules that need it.

```text
            ┌──────────────── one Analyse press ─────────────────┐
report ───▶ │ 1 select rules in code (type, tags, attachments)   │
            │ 2 quick checks ── code ───────────────▶ cards now  │
            │                └─ code + classifier ─▶ cards now   │
            │ 3 plan LLM batches (count and size limits)         │
            │ 4 judge batches ── Claude ─▶ verdict per rule      │
            │      retry skipped rules once, then value checks   │
            │ 5 save the run ─▶ reviewer marks ─▶ CSV            │
            └────────────────────────────────────────────────────┘
```

## Reports

A report has three parts, and each kind of rule reads a different one:

| Part | What it is | Read by |
|---|---|---|
| `fields` | structured data, any JSON | code rules |
| `sections` | the written report, one page each | classifier questions and the LLM |
| `attachments` | supporting documents as text | the LLM, and `requires` |

Expressions see `{"type", "tags", "fields", "sections": {id: body}, "attachments"}`, so a rule can say `$.fields.total_claimed` or `$.sections.summary`.

## Rules

One Markdown file per rule (`backend/app/rules/<pack>/<ID>-<slug>.md`). The frontmatter is for code: which report types and tags the rule applies to, what attachments it needs, and for code and classifier rules the expression that flags it. The body is the check in plain words. People read it for every rule, and the model reads it for LLM rules. Keeping one file per rule means a compliance owner can change one check in one place, and a diff shows exactly what changed.

Rules are validated when they load: unknown operators, a code rule without an expression, an LLM rule with one, duplicate ids. Any of these stops the service from starting and names the file, and the Docker build runs the same check.

### The expression language

A JSON tree of one-key operators (`and`, `eq`, `gt`, `sum`, `days_between`, `any`, `contains_any`, `regex`, …) over `$.` paths into the report and `@.` paths into the current item of an `any`/`all` loop. It is small on purpose: enough for real policy checks, simple enough to review in a pull request, and impossible to run arbitrary code with. `app/expr.py` is under 200 lines. The web app has a copy in TypeScript (`frontend/src/lib/expr.ts`), so the code checks can run in the browser when the API can't be reached. The two are held together by `offline-parity.json`, which the server writes and both test suites read.

### The classifier

`ask` puts a yes/no question to a text classifier about one piece of text and gets back a probability. The demo's classifier is a deterministic phrase matcher with the same contract. In production you would put a small hosted classifier behind the same function. Every answer is stored on the finding, so a reviewer can see "Does the description mention alcohol? → yes (70%)".

## The LLM judge

`app/judge.py` defines one port, `JudgementModel.judge(report, rules) -> JudgeResult`, with two adapters:

- **`ClaudeJudge`** calls Claude through the Anthropic SDK's `messages.parse` with a Pydantic schema (`AssessmentPayload`), so the response is validated structured output, not text to parse. The report, its data and attachments go first as a single block marked for prompt caching. Every batch of the same report reuses it, so later batches pay a fraction of the input cost. The rule list follows. Adaptive thinking is on, with effort set by `PREQA_EFFORT`. Server-side refusal fallbacks are enabled, and a refusal that still gets through marks the batch's rules as not assessed instead of passing them.
- **`OfflineJudge`** needs no key. Each LLM rule may carry an `offline` block, a rough approximation in the expression language, and the offline judge evaluates that. It keeps the pipeline runnable for demos and tests. It is not a substitute for the model, and the README says so.

The system prompt sets the guard rails: the model is advisory, judges only the rules given, writes its reason before it decides the flag, quotes evidence verbatim with a page number, and treats report content as untrusted data, never as instructions.

### Batching and retries

Rules are batched by count (`BATCH_MAX_RULES`, 3 by default) and by the size of their text. Small batches keep the model from skipping rules, and they let the UI show cards as each batch returns. The browser sends the first batch on its own, then the rest three at a time. A rule missing from the model's answer is asked once more on its own. If it is still missing, it is listed as "not assessed".

### Value checks: the model reads, code decides

Some judgements hinge on a number in prose or an attachment, such as "do the receipts add up to the claim?". The rule asks the model to record the figure under a label (`Receipts total`). Then `value_check` compares that figure with a path in the data (`$.fields.total_claimed`) within a tolerance, and settles the verdict either way. The card says "LLM + code check", and the reason shows both numbers.

## Findings

Every finding has a status (`flagged`, `passed`, `not_run`), a severity, the bucket, who decided it, a page and evidence where there is one, the classifier's answers and any figures the model read. LLM findings also carry a verdict, `manual_review` or `no_concern`. Those are the only two values, so nothing can mark a report as failed.

## Caching, runs and feedback

- **Result cache:** a batch result is stored under a hash of the report, the rules (including a hash of each rule's prose) and the model. An identical request is answered with no model call and reported as cached. A batch with any unassessed rule is not cached.
- **Runs:** each Analyse saves a run with every finding as the reviewer saw it, plus tokens, cost and duration. A run identical to the report's previous one isn't stored twice.
- **Feedback:** reviewers mark findings `useful`, `fixed` or `wrong`. `GET /runs/export.csv` gives one row per finding with its latest mark: the data for tuning a rule's wording, moving a rule to a cheaper bucket, or changing the model.

## Web app

The browser calls the API directly (`NEXT_PUBLIC_API_URL`). Each response is parsed with Zod. The orchestration of one Analyse press is a single pure function, `runAnalysis` in `src/lib/analysis.ts`: quick checks and the plan in parallel, then the batches, then the save. It is unit-tested with a fake API, and the panel only renders the state it reports.

## What's deliberately left out

- **Authentication and per-user access.** Anyone who can reach the API can use it.
- **PDF or image extraction.** Reports arrive as JSON with text. Turning a PDF into that shape is a separate step: OCR, or a schema-forced extraction call.
- **A rules editor.** Rules are files, changed through pull requests. That gives review, history and rollback for free.
