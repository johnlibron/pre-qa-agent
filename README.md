# Pre-QA Agent

Checks a report against compliance rules **before** a human reviewer sees it, and shows what the reviewer would probably send back. Each finding says which rule fired, why, and where in the report the evidence is.

The design rule is **code first, the LLM only where judgement is needed**:

| Bucket | Decided by | Example |
|---|---|---|
| Code | a JSON expression over the report's data, instantly | "the claimed total equals the sum of the lines" |
| Code + classifier | the same, plus a yes/no question about free text, answered by a local ML model | "a meal line mentions alcohol" |
| LLM judgement | Claude reading the report, in batches | "the notes mention a personal weekend without excluding it" |

Most rules never touch the model. The ones that do return a structured verdict per rule: a reason, a page, a verbatim evidence quote and any figure they were asked to read. Code can then overrule that verdict from the figure. The agent is advisory: it flags what a person should look at, and never passes or fails a report.

It works for any kind of report. Rules are Markdown files in packs, and a report is JSON with data, written sections and attachments. Attachments can be real files: scanned documents and PDFs are read with Tesseract OCR, and site photos have their date stamps read, so the checks and the model see what the files actually say. The demo ships three unrelated packs, **expense claims**, **workplace incident reports** and **property valuations**, with six made-up sample reports. The valuation sample VAL-3001 is built to fail every check, so each kind of rule fires.

| Part | Stack |
|---|---|
| API | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2 (SQLite), Anthropic SDK |
| Web | Next.js 16, React 19, TypeScript, TanStack Query 5, Zod 4, Tailwind CSS 4 |
| Tests | pytest, Jest + React Testing Library, Playwright |

![The review page: the report on the left, the Pre-QA panel with critical findings on the right](docs/screenshot-review.png)

| Evidence jump | Rules |
|---|---|
| ![Clicking a finding scrolls to its page and highlights the quote](docs/screenshot-evidence.png) | ![The rules browser with a value-checked LLM rule expanded](docs/screenshot-rules.png) |

| Scans and photos read by OCR |
|---|
| ![The attachments panel: a scanned title search read by OCR, a half-scanned PDF, and site photos with their date stamps, one in red because it isn't the inspection date](docs/screenshot-attachments.png) |

## What it does

- **Answers fast:** code and classifier rules are decided as soon as you press Analyse, before any model call. LLM cards then arrive batch by batch.
- **Shows its working:** every card says who decided it (code, classifier, LLM or LLM + code check), the classifier's probability, and the figures the model read.
- **Points at the evidence:** clicking a card scrolls the report to its page and highlights the quoted sentence.
- **Reads scans and photos:** upload a PDF, a scan or a photo to a report. A PDF's text layer is used where it has one; scanned pages and images are read with Tesseract OCR. The text becomes the attachment the rules and the model read, and each photo's burned-in date stamp is read and checked against the inspection date. The original stays viewable next to what was read from it.
- **Uses a real text classifier:** yes/no questions about free text are answered by a zero-shot NLI model ([DeBERTa-v3 base](https://huggingface.co/cross-encoder/nli-deberta-v3-base), quantized ONNX, on the CPU, about 20 ms a question) that scores whether the text entails a statement. No key or network is needed once it's downloaded. A phrase matcher is the fallback.
- **Never drops a rule silently:** a rule that needs an attachment the report lacks is listed under "Checks that could not run", with the reason. So is a rule the model skips twice.
- **Checks the report's shape first:** each report type has a schema of its fields and sections. While a report breaks it, Analyse is disabled and the problems are listed; a reviewer can override with a reason, which is saved with the run.
- **Gates the release:** critical findings block a report's release until each is fixed or overridden by a named reviewer with a written reason, one by one or all at once. Every override and release is recorded with the run.
- **Learns from reviewers:** each run is saved. Reviewers mark findings as useful, fixed or wrong, and the Runs page exports every finding and mark as CSV.
- **Lets you add rules, through a release gate:** write a new rule on the Rules page and try it on a report before saving. It's saved as the same Markdown file as the bundled rules, as a draft. **Publish release** makes the drafts live only if every rule loads, no code or classifier rule catches less on the reports, and the model rule tests pass. Every release is kept, and any earlier one can be rolled back to.
- **Lets you try fixes:** edit a report's JSON (or copy it to a new one), analyse again and watch the finding clear. Identical requests come back from a cache at no cost.
- **Knows who a report is for:** a report can name its `client`, and a rule can list the `clients` it applies to, so one client's own requirements (a stricter sales-evidence window, say) run only on that client's reports. Rules that name no client run for everyone.
- **Has feature switches:** turn the Pre-QA panel, overrides or model choice off, or on only for some report types, from the Switches page, with who changed what.
- **Lets you pick the model per analysis:** list the models people may choose in `PREQA_MODELS`, and the panel shows a picker next to Analyse. Each request can name its model; the default is `PREQA_MODEL`.
- **Falls back when a model can't be reached:** set `PREQA_FALLBACK_MODEL` (for example a local Ollama model), and a spent quota or a network error is answered by it instead, with a notice on the panel.
- **Runs without a key:** with no API key, each LLM rule's rough offline approximation stands in for the model, so the whole pipeline runs locally. Set `PREQA_MODEL` to a free local model through Ollama, or to Claude.
- **Guards the model's answer:** the reply must fit a schema, the reason comes before the flag, a quote is shown only if it's really in the report, code settles figures, skipped rules are asked again, and every verdict is advisory.

## Documentation

| Document | Read it to |
|---|---|
| [`docs/LIFECYCLE.md`](docs/LIFECYCLE.md) | follow one valuation report through every step: rule selection, code and classifier checks, LLM batches, the exact prompt, value checks, the cache, saved runs, reviewer marks, and the lifecycle of a rule |
| [`docs/SETUP-FROM-SCRATCH.md`](docs/SETUP-FROM-SCRATCH.md) | see how the project was built stage by stage, run it, switch on Claude, and add your own kind of report |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | understand why it's designed this way |
| [`backend/app/rules/README.md`](backend/app/rules/README.md) | write rules: the format, the three buckets and every operator |

## Repository layout

```text
backend/                FastAPI service, evaluation engine, LLM judge and CLI
backend/app/rules/      Rule packs: one Markdown file per rule (see its README)
backend/app/samples/    Sample reports (synthetic)
frontend/               Next.js app
docs/                   Lifecycle walkthrough, setup guide, architecture notes and screenshots
```

## Quick start (Docker only)

Needs Docker with Compose v2 and Make.

```bash
make up
```

| Service | URL |
|---|---|
| Web app | <http://localhost:3200> |
| API docs (Swagger) | <http://localhost:8200/docs> |

Open a report and press **Analyse**. Stop with `make down`, or `make reset` to also delete saved runs and edits. To change ports, copy `.env.example` to `.env`.

### Choosing the judge

| `PREQA_MODEL` | Cost | Notes |
|---|---|---|
| `offline` (default) | free | not a model: each LLM rule's rough approximation in code |
| `gemini:gemini-3.5-flash-lite` (any Gemini model) | free tier, rate limited | needs `GEMINI_API_KEY` from Google AI Studio. Google may use free-tier prompts, so made-up reports only |
| `ollama:qwen2.5:7b` (any Ollama model) | free | an open model on your machine; `make ollama` runs it in Docker. Private, but slow on a CPU (about 2½ minutes a batch here) and a weaker reader |
| `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` | per token | needs `ANTHROPIC_API_KEY` |

Every LLM rule has test cases; `make evals JUDGE=<model>` scores the rules against them (see [model rule tests](docs/LIFECYCLE.md#model-rule-tests)), and **Compile from the text** on the rule form writes a code rule's expression from its plain words.

For Gemini's free tier, create a key in Google AI Studio and put it in `.env`:

```bash
PREQA_MODEL=gemini:gemini-3.5-flash-lite
GEMINI_API_KEY=...
```

For a free local model:

```bash
make ollama                      # starts Ollama in Docker and pulls qwen2.5:7b (~4.7 GB)
# then in .env:  PREQA_MODEL=ollama:qwen2.5:7b  and  COMPOSE_PROFILES=ollama
make up
```

Every model gets the same system prompt, report block, rules block and answer schema, and the same guardrails apply. The How it works page shows the system prompt the server is using.

For Claude, copy `.env.example` to `.env` and set:

```bash
PREQA_MODEL=claude-opus-5-5      # or claude-sonnet-5-5, claude-haiku-5-5
ANTHROPIC_API_KEY=sk-ant-...
```

Then `make up` again. The header shows which judge is in use, and each run records its tokens and cost. The service refuses to start with a model that has no price row, so a run is never reported as free by mistake.

## Local development

Needs Python 3.12 and Node.js 22.12 or newer. Run `make help` to see every task.

```bash
make api-setup && make api      # API on :8200
make web-setup && make web      # web on :3200 (another terminal)
make classifier-model           # optional: the NLI model for classifier rules (~250 MB); phrases are used without it
```

For OCR outside Docker, install Tesseract (`sudo apt install tesseract-ocr` or `brew install tesseract`). Without it, PDF text layers still work, the samples fall back to their typed transcripts, and the photo-date check is listed as "could not run". The Docker image has both Tesseract and the model.

| Task | Command |
|---|---|
| API tests | `make api-test` |
| API lint | `make api-lint` |
| Web tests | `make web-test` |
| Web lint and types | `make web-lint` |
| End-to-end | `make e2e` (starts the API and a production web build) |

### Command line

Review a sample or any report file without the web app. The command exits 1 when a critical rule is flagged, so it can gate a pipeline:

```bash
make review REPORT=EXP-1002
cd backend && .venv/bin/python -m app.cli path/to/report.json --rules path/to/rules --json
```

## Bring your own reports and rules

A report is JSON:

```json
{
  "id": "PR-0042",
  "title": "Supplier onboarding: Acme Ltd",
  "type": "supplier_onboarding",
  "tags": ["high-risk"],
  "fields": { "annual_spend": 250000, "insurance_expiry": "2027-03-31" },
  "sections": [{ "id": "summary", "title": "Summary", "body": "..." }],
  "attachments": { "insurance_certificate": "..." }
}
```

Rules are Markdown files, one per check, with frontmatter for code and a body in plain words. Write them in a folder per pack and point `RULES_DIR` at it. [`backend/app/rules/README.md`](backend/app/rules/README.md) covers the format, the three buckets and every operator. A malformed rule file stops the service from starting and names the file.

Load reports through the web app (**New report from this one**), `PUT /reports/{id}`, `POST /review/inline` or the CLI. Attach files in the web app's **Attachments and photos** panel or with `POST /reports/{id}/files`; a sample can also list them in `files`, as VAL-3001 does.

## API

| Endpoint | What it does |
|---|---|
| `POST /evaluations/quick` | Decide every code and classifier rule and list the ones that can't run. No model call. |
| `POST /evaluations/plan` | The LLM rules that apply, split into batches. No model call. |
| `POST /evaluations` | Judge one batch of LLM rules (cached). |
| `POST /review` / `POST /review/inline` | All of the above in one call, for a stored report or one in the body. |
| `GET /reports`, `GET/PUT/DELETE /reports/{id}` | List, read, edit or upload, and reset reports. |
| `GET/POST /reports/{id}/files`, `GET /reports/{id}/files/{file}/content`, `DELETE /reports/{id}/files/{file}` | A report's documents and photos with the text and date stamps read from them; upload (multipart: `file`, `kind`, `attachment` or `caption`); the original; remove. |
| `GET /reports/{id}/validation` | Whether the report keeps to its type's schema. Analysis of one that doesn't is refused (409) unless it carries a `validation_override` with a name and reason. |
| `GET /switches`, `PUT /switches/{name}`, `GET /reports/{id}/features` | Feature switches: list, change (`on`, `report_types`, `by`), and which apply to a report. |
| `GET /rules`, `GET /rules/{id}`, `POST/PUT/DELETE /rules…`, `POST /rules/try` | The live rules (`?view=draft` for the working copy); draft edits; try a draft on a report. |
| `GET /releases`, `POST /releases/check`, `POST /releases`, `POST /releases/{id}/rollback`, `DELETE /releases/pending` | Rule releases: history and unreleased changes, the gate, publish, roll back, discard. |
| `POST /runs`, `GET /runs`, `POST /runs/{id}/feedback`, `GET /runs/export.csv` | Saved runs, reviewer marks and the CSV export. |
| `GET /runs/{id}/gate`, `POST /runs/{id}/overrides`, `POST /runs/{id}/overrides/all`, `DELETE /runs/{id}/overrides/{rule_id}`, `POST /runs/{id}/release` | The release gate: what blocks a run, overrides with a reason, and the release. |
