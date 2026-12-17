# Setting it up from scratch

How this project was built from an empty repository, in the order it was built, and how to run it, extend it and add your own kind of report. Each stage was one pull request, so each stage also works on its own.

| Stage | Pull request | What it adds |
|---|---|---|
| 1 | API, rules engine and LLM judge | the whole pipeline, usable from the command line and over HTTP |
| 2 | Web app | review page, rules browser, runs and reviewer marks |
| 3 | Docker stack, end-to-end tests and docs | `make up`, Playwright, README and architecture notes |
| 4 | CI | GitHub Actions running all of the above on every pull request |
| 5 | Lifecycle, valuation pack and rule authoring | this guide, [`LIFECYCLE.md`](LIFECYCLE.md), the property valuation pack, adding rules from the web app |

## Contents

1. [What you need](#1-what-you-need)
2. [Run it](#2-run-it)
3. [Stage 1: the API, rules engine and judge](#3-stage-1-the-api-rules-engine-and-judge)
4. [Stage 2: the web app](#4-stage-2-the-web-app)
5. [Stage 3: Docker, end-to-end tests and docs](#5-stage-3-docker-end-to-end-tests-and-docs)
6. [Stage 4: CI](#6-stage-4-ci)
7. [Switching on Claude](#7-switching-on-claude)
8. [Adding your own kind of report](#8-adding-your-own-kind-of-report)
9. [Configuration reference](#9-configuration-reference)
10. [Troubleshooting](#10-troubleshooting)

## 1. What you need

| To | You need |
|---|---|
| run it | Docker with Compose v2, and Make |
| develop the API | Python 3.12 |
| develop the web app | Node.js 22.12 or newer (`frontend/.nvmrc` pins the version CI uses) |
| use Claude as the judge | an Anthropic API key (optional: everything runs offline without one) |
| read scans and photos outside Docker | Tesseract (`sudo apt install tesseract-ocr`); the image has it |
| the ML text classifier outside Docker | `make classifier-model` (~250 MB, once); the image has it |

## 2. Run it

```bash
git clone https://github.com/johnlibron/pre-qa-agent.git
cd pre-qa-agent
make up
```

`make up` runs `docker compose up -d --build --wait`. It builds both images, starts them and waits until both health checks pass.

| Service | URL |
|---|---|
| Web app | <http://localhost:3200> |
| API docs (Swagger) | <http://localhost:8200/docs> |

Open **Valuation: Townhouse 4, 14 Wattle Grove, Riverbend** and press **Analyse**: all fifteen rules flag. Its **Attachments and photos** panel shows the scanned title search, the half-scanned strata report and the site photos, each with what OCR read. Then `make logs` to follow the logs, `make down` to stop, or `make reset` to stop and delete saved runs, edited reports and the rules you added.

Without Docker, in two terminals:

```bash
make api-setup && make api      # API on :8200, reloads on change
make web-setup && make web      # web on :3200, hot reload
```

## 3. Stage 1: the API, rules engine and judge

The backend was built from the inside out: the expression language first, then the things that use it, then storage and HTTP last. Each module has its tests.

### 3.1 Scaffold

```text
backend/
  app/            the package
  tests/          pytest
  pyproject.toml  ruff (line length 120) and pytest settings
  requirements.txt       fastapi, uvicorn, pydantic, pydantic-settings, sqlalchemy, pyyaml, anthropic
  requirements-dev.txt   + pytest, httpx, ruff
  Dockerfile
```

```bash
python3.12 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements-dev.txt
```

Versions are pinned exactly, so a build next month installs what was tested today.

### 3.2 The modules, in build order

| # | Module | Responsibility | Key decisions |
|---|---|---|---|
| 1 | `expr.py` | the expression language: `$.`/`@.` paths and ~25 one-key operators | JSON, not Python: reviewable in a pull request and can't run arbitrary code. `validate()` rejects unknown operators at load time |
| 2 | `rules.py` | parse rule files, validate them, load packs; write rules back as Markdown | one file per check; frontmatter for code, body for people and the model; a bad file stops start-up and names itself |
| 3 | `reports.py` | the report model; the data view for expressions; the paged text for the model; locate a quote's page | sections are pages, so evidence can point at a page |
| 4 | `classifier.py` | answer `ask` questions with a probability; record every answer and its engine | a local zero-shot NLI model (DeBERTa-v3, ONNX) tests the text against the ask's statement; a phrase matcher is the fallback when the model isn't downloaded |
| 4a | `documents.py` | read files: PDF text layers, Tesseract OCR for scans and images, photo date stamps | OCR results cached by content hash; without Tesseract, typed transcripts stand in and photo checks say why they can't run |
| 5 | `judge.py` | the judgement port and two adapters: `ClaudeJudge` and `OfflineJudge`; prices and cost | structured output, a cached report block, adaptive thinking, server-side refusal fallback; an unknown model refuses to start |
| 6 | `engine.py` | select → quick checks → plan batches → judge → retry → value checks → findings; the cache key | everything that decides *which* rules run is code; a value check lets code settle a figure the model read |
| 7 | `config.py` | settings from the environment and `.env` | sensible defaults so it runs with no configuration |
| 8 | `db.py` | SQLite through SQLAlchemy: edited reports, runs, feedback, the result cache | sample files on disk are never modified |
| 9 | `service.py` | wires it all together for the API and the command line; rule authoring | the one place that owns the rules list and the judge |
| 10 | `main.py` | FastAPI endpoints | thin; every rule of the domain lives in the engine and service |
| 11 | `cli.py` | `python -m app.cli REPORT` | exits 1 on a critical flag, so it can gate a pipeline |

### 3.3 Rule packs and samples

```text
backend/app/rules/
  README.md                 the rule-writing guide
  expense-claim/            EXP-001 … EXP-013
  incident-report/          INC-001 … INC-012
  property-valuation/       VAL-001 … VAL-014
backend/app/samples/
  EXP-1001.json  EXP-1002.json  INC-2001.json  INC-2002.json  VAL-3001.json  VAL-3002.json
```

Each pack has at least one sample that trips most of its rules and one that mostly passes. All names, addresses and figures are made up.

### 3.4 The API

| Method and path | Purpose |
|---|---|
| `GET /up`, `GET /info` | health; judge, rule counts, packs, report types |
| `GET /reports`, `GET /reports/{id}` | list; one report with its pages and available inputs |
| `PUT /reports/{id}`, `DELETE /reports/{id}` | save an edit or a new report; undo an edit |
| `GET /rules`, `GET /rules/{id}` | every rule, with its file as Markdown |
| `POST /rules`, `PUT /rules/{id}`, `DELETE /rules/{id}` | add, change or delete your own rules |
| `POST /rules/try` | run a draft rule against one report without saving it |
| `POST /evaluations/quick` | code and classifier rules, plus rules that can't run |
| `POST /evaluations/plan` | the LLM batches |
| `POST /evaluations` | judge one batch (cached) |
| `POST /review`, `POST /review/inline` | the whole pipeline in one call, for a stored report or one in the body |
| `POST /runs`, `GET /runs`, `GET /runs/{id}` | save and read runs |
| `POST /runs/{id}/feedback` | a reviewer mark |
| `GET /runs/export.csv` | every finding of every run with its latest mark |

### 3.5 Check it

```bash
make api-test        # pytest
make api-lint        # ruff check + ruff format --check
make review REPORT=VAL-3001
```

`ClaudeJudge` is tested with a fake client that checks the exact request (model, thinking, effort, cache control, structured output) and the handling of refusals, so the suite needs no key.

## 4. Stage 2: the web app

### 4.1 Scaffold

Next.js 16 (App Router) with React 19, TypeScript, Tailwind CSS 4, TanStack Query 5 for server state, Zod 4 to validate every API response, Jest with React Testing Library, and ESLint.

```text
frontend/src/
  app/                 page.tsx (review), rules/, runs/, how-it-works/, layout, providers
  components/          SiteHeader, PreQaPanel, FindingCard, ReportPreview, ReportEditor, RuleEditor, RuleBody, Badge, Button, Card
  lib/
    api.ts             Zod schemas and the typed API client
    analysis.ts        one Analyse press: quick + plan, then batches, then save
    rule-form.ts       the rule editor's form, templates and validation
    highlight.ts       find and mark the quoted evidence in a page
    format.ts          labels and number formatting
  test/                fixtures and Jest set-up
```

### 4.2 What each page does

| Page | What it does |
|---|---|
| **Review** (`/`) | report list, the paged report and the Pre-QA panel. Analyse shows the quick-check cards at once and the LLM cards batch by batch. Clicking a card scrolls to its page and highlights the quote; **Fix this** edits that page and analyses again. Reviewers mark findings. The attachments panel lists the documents the checks need, added or missing, and takes uploads. Edit the report as JSON, undo, or copy it to a new report |
| **Rules** (`/rules`) | every rule by pack and bucket, with its body, expression and file. **New rule**, **Try it**, **Save rule**; edit or delete your own; copy a bundled rule |
| **Runs** (`/runs`) | every saved run with its counts, cost, duration and marks; CSV export |
| **How it works** (`/how-it-works`) | the three buckets, the steps and the guard rails, with this server's live numbers |

### 4.3 Check it

```bash
make web-lint        # eslint + tsc
make web-test        # jest
make web-ci          # both, plus a production build
```

## 5. Stage 3: Docker, end-to-end tests and docs

* **`backend/Dockerfile`**: Python 3.12 slim. It validates every rule file during the build (a bad rule fails the build), runs as a non-root user, keeps data in `/app/data` and has a health check on `/up`.
* **`frontend/Dockerfile`**: multi-stage Node build of a standalone Next.js server. `NEXT_PUBLIC_API_URL` is a build argument.
* **`docker-compose.yml`**: the two services, the `api-data` volume (the database and the rules you add) and health-gated start-up.
* **`Makefile`**: one entry point for everything; `make help` lists the targets.
* **`.env.example`**: ports, the judge model and the API key.
* **Playwright** (`frontend/e2e/`): runs against the real API, with the offline judge, a fresh database and a throwaway rules folder, and a production build of the web app. It covers analysing a claim, evidence jumps, reviewer marks and the CSV, a missing attachment, editing a report and checking again, the rules browser, the valuation that fails every check, and adding a rule end to end.

```bash
make e2e
```

## 6. Stage 4: CI

`.github/workflows/ci.yml` runs on every pull request and on pushes to `main`. It has three jobs in parallel:

| Job | Runs |
|---|---|
| API | `pip install`, `ruff check`, `ruff format --check`, `pytest` |
| Web | `npm ci`, lint, typecheck, Jest, `next build` |
| End-to-end | Python and Node set-up, Playwright with Chromium; uploads the report on failure |

The pull requests are stacked, each based on the one before, so CI on the last one tests the whole application.

## 7. Switching on a model: Claude, Gemini, or a free local one

```bash
cp .env.example .env
```

```bash
PREQA_MODEL=claude-opus-5-5      # or claude-sonnet-5-5, claude-haiku-5-5
ANTHROPIC_API_KEY=sk-ant-...
```

Then `make up` again. The header changes from `offline (no API key)` to the model name. LLM cards change from the grey **LLM rule · offline** badge to the purple **LLM judgement**, and each run records its tokens and cost. [`LIFECYCLE.md`, section 11](LIFECYCLE.md#11-step-5-llm-judgement) shows exactly what is sent.

For a free hosted model, use Gemini's free tier: create a key in Google AI Studio, then set `PREQA_MODEL=gemini:gemini-3.5-flash-lite` and `GEMINI_API_KEY` in `.env`. It's fast, but rate limited, and Google may use free-tier prompts to improve its products, so use it with made-up reports only.

For a free model on your own machine, use Ollama instead. `make ollama` starts it in Docker and pulls `qwen2.5:7b`; then set `PREQA_MODEL=ollama:qwen2.5:7b` and `COMPOSE_PROFILES=ollama` in `.env`, and run `make up`. It's slow on a CPU (151 s for a batch of three rules on this 12-core machine with no GPU) and a weaker reader, but it costs nothing and the report never leaves your machine. [`LIFECYCLE.md`, section 19](LIFECYCLE.md#19-offline-stand-in-a-local-model-gemini-or-claude) compares the four judges.

## 8. Adding your own kind of report

Worked through for a kind of report the repository doesn't ship: a supplier onboarding check.

### 8.1 Shape the report

Decide what goes where:

* **`fields`**: anything a rule compares or counts (amounts, dates, names, flags, lists).
* **`sections`**: the written report, one page each, in reading order.
* **`attachments`**: supporting documents as text (certificates, extracts, statements).

```json
{
  "id": "SUP-0001",
  "title": "Supplier onboarding: Northwind Freight",
  "type": "supplier_onboarding",
  "tags": ["high-risk"],
  "note": "What this sample is for.",
  "fields": {"annual_spend": 250000, "insurance_expiry": "2026-12-31", "onboarded": "2026-12-01", "approver": null},
  "sections": [
    {"id": "summary", "title": "Summary", "body": "..."},
    {"id": "due_diligence", "title": "Due diligence", "body": "..."}
  ],
  "attachments": {"insurance_certificate": "..."}
}
```

Save it with `PUT /reports/SUP-0001`, or open any report in the web app, press **New report from this one** and replace the JSON, or add the file to `backend/app/samples/`.

### 8.2 Sort each check into the cheapest bucket that can decide it

| Check | Bucket | Why |
|---|---|---|
| an approver is named | code: `absent: $.fields.approver` | a missing field |
| insurance runs at least 90 days past onboarding | code: `lt: [{days_between: [...]}, 90]` | date arithmetic |
| the summary says why the supplier is needed | text: `ask` with phrases | a yes/no question about one paragraph |
| the certificate covers the services in the summary | llm | needs reading two documents together |
| the insured amount on the certificate is at least the annual spend | llm + `value_check` | the model finds the figure, code compares it |

### 8.3 Write the rules

Either on the Rules page (**New rule**, then **Try it** against SUP-0001, then **Save rule**), or as files in a new pack folder:

```markdown
---
id: SUP-001
title: An approver is named
bucket: code
severity: critical
section: summary
applies_to: [supplier_onboarding]
when:
  absent: $.fields.approver
wording: No one is named as approving this supplier.
---
* **Trigger:** the approver field is empty.
```

```markdown
---
id: SUP-004
title: The insured amount covers the annual spend
bucket: llm
severity: critical
section: due_diligence
applies_to: [supplier_onboarding]
requires: [insurance_certificate]
value_check:
  label: Insured amount
  path: $.fields.annual_spend
  tolerance: 0
offline:
  values:
    Insured amount:
      regex: [$.attachments.insurance_certificate, "insured amount:?\\s*\\$?([\\d,]+)"]
wording: The insurance certificate doesn't show the insured amount the onboarding relies on.
---
* **Needs:** the insurance certificate.
* **How to check:** find the insured amount on the certificate and record it with the label "Insured amount".
* Code compares the figure with the annual spend: the model only reads it.
```

Write the body of an LLM rule for the model: what to read, **Flag when**, **Do not flag when**. For a value check, ask it only to *record* a figure under the exact label.

### 8.4 Check it

```bash
make review REPORT=path/to/SUP-0001.json                 # every rule, from the command line
cd backend && .venv/bin/python -m app.cli path/to/SUP-0001.json --rules path/to/rules --json
```

Add a sample that trips each rule and one that passes, and a test like `backend/tests/test_valuation_pack.py` that pins which rules flag and who decided them.

### 8.5 Make it permanent

Released rules added in the web app are files under `CUSTOM_RULES_DIR/<pack>/` (unreleased drafts are under `RULE_DRAFTS_DIR`). Copy the pack folder into version control, then either move it under `backend/app/rules/` or mount it and set `RULES_DIR`:

```yaml
# docker-compose.yml, api service
volumes: ["./my-rules:/rules:ro"]
environment:
  RULES_DIR: /rules
```

## 9. Configuration reference

| Variable | Default | Meaning |
|---|---|---|
| `API_PORT`, `WEB_PORT` | 8200, 3200 | host ports for Docker and `make api`/`make web` |
| `PREQA_MODEL` | `offline` | `offline`, `ollama:<model>`, `gemini:<model>`, `claude-opus-5-5`, `claude-sonnet-5-5` or `claude-haiku-5-5` |
| `PREQA_MODELS` | – | other models a request may choose, comma-separated (the panel shows a picker) |
| `PREQA_FALLBACK_MODEL` | – | a model to answer when the chosen one can't be reached, e.g. `ollama:qwen2.5:7b` |
| `PREQA_FALLBACK_MINUTES` | `10` | how long the chosen model rests after it couldn't be reached |
| `ANTHROPIC_API_KEY` | – | needed for any Claude model |
| `PREQA_EFFORT` | `medium` | how hard Claude thinks: `low` to `max` |
| `OLLAMA_URL` | `http://localhost:11434` (Docker: `http://ollama:11434`) | where Ollama listens, for `PREQA_MODEL=ollama:<model>` |
| `OLLAMA_NUM_CTX` | 16384 | Ollama's context window; it must hold the whole report |
| `OLLAMA_TIMEOUT_SECONDS` | 900 | how long one batch may take |
| `COMPOSE_PROFILES` | – | `ollama` makes `make up` start the Ollama service |
| `GEMINI_API_KEY` | – | for `PREQA_MODEL=gemini:<model>`; from Google AI Studio |
| `GEMINI_PRICE_IN`, `GEMINI_PRICE_OUT` | 0 | US$ per million tokens, if your Gemini project is billed |
| `BATCH_MAX_RULES` | 3 | LLM rules per request |
| `BATCH_MAX_CHARS` | 24000 | rule text per request |
| `OFFLINE_DELAY_SECONDS` | 0.6 | pause per offline batch, so the UI shows batches arriving |
| `RULES_DIR` | `backend/app/rules` | the bundled packs |
| `CUSTOM_RULES_DIR` | `backend/data/rules` | rules added in the web app (in Docker: `/app/data/rules`, in the volume) |
| `RULE_DRAFTS_DIR` | `rules-drafts` beside `CUSTOM_RULES_DIR` | unreleased rule edits, the working copy a release publishes (in Docker: `/app/data/rules-drafts`, in the volume) |
| `DATABASE_URL` | `sqlite:///backend/data/preqa.db` | runs, marks, edits and the cache |
| `FILES_DIR` | `backend/data/files` | uploaded documents and photos (in Docker: `/app/data/files`, in the volume) |
| `MAX_UPLOAD_MB` | 15 | the largest file an upload accepts |
| `GATE_BLOCKS_NOT_RUN` | `true` | whether a critical check that couldn't run blocks the release (one the model didn't answer always does) |
| `OVERRIDE_MIN_REASON` | 20 | the shortest reason an override accepts, in characters (release and validation overrides) |
| `SCHEMAS_DIR` | `backend/app/schemas` | the report schemas checked before analysis |
| `VALIDATION_OVERRIDE` | `true` | whether a reviewer may analyse a report that breaks its schema, with a reason (the default of the `validation_override` switch) |
| `CLASSIFIER` | `auto` | `auto` (the NLI model if downloaded, else phrases), `nli` or `phrases` |
| `CLASSIFIER_MODEL_DIR` | `backend/models/nli-deberta-v3-base` | where `make classifier-model` puts the model |
| `WEB_ORIGINS` | `http://localhost:3200` | CORS origins, comma-separated |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8200` | where the web app finds the API (build-time) |

## 10. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| the API won't start: `RuleFileError: …/XYZ-001.md: …` | that rule file is malformed; the message says what is wrong |
| the API won't start: `PREQA_MODEL='…' has no price row` | use one of the model ids in section 9, or add a price row in `judge.py` |
| the cards say **LLM rule · offline** | no model is configured; see section 7 |
| Analyse fails with "Can't reach Ollama" | start it with `make ollama`, and set `COMPOSE_PROFILES=ollama` so `make up` keeps it running |
| Analyse fails with "Ollama has no model" | pull it: `make ollama OLLAMA_MODEL=<model>` |
| Analyse fails with "Gemini's rate limit was reached" | the free tier allows only a few requests a minute; wait and analyse again |
| Analyse fails with "Gemini's free daily quota … is used up" | the free tier limits requests a day per model (20 for some Flash models), and analysing one report takes several. It isn't retried. Switch `PREQA_MODEL` to another Gemini model, which has its own quota, or wait for the reset |
| Analyse fails with "Gemini's … is busy" | Google is overloaded for that model ("high demand"). The judge already retried twice, after 5 s and 20 s; try again later, or switch `PREQA_MODEL` to another Gemini model |
| a rule is listed under "Checks that could not run" | the report lacks an attachment the rule `requires`; the card names it |
| a rule you added doesn't run on a report | its `applies_to` or `tags` don't match the report; **Try it** says "doesn't apply" |
| `make e2e` fails on "edited" or on counts | Playwright reused an API already on port 8200 (for example the Docker stack) whose database has your edits; `docker compose stop`, then run it again |
| the photo-date check is listed as "could not run" | Tesseract isn't installed, so no stamp was read; install it or use Docker |
| the header says `Classifier: phrases` | the NLI model isn't downloaded; `make classifier-model` |
| the port is in use | set `API_PORT` / `WEB_PORT` in `.env` |
| you want to start over | `make reset` deletes the volume: runs, marks, edits and the rules you added |
