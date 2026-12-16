"use client";

import { useQuery } from "@tanstack/react-query";
import { Card } from "@/components/Card";
import { api } from "@/lib/api";

const BUCKETS = [
  {
    name: "Code",
    when: "Instantly, no model",
    body: "A JSON expression over the report's data: totals that must add up, dates in order, a receipt above a threshold, an owner on every action.",
  },
  {
    name: "Code + classifier",
    when: "Instantly, no model",
    body: "The same, with a yes/no question about one piece of free text (“does the summary state a business purpose?”) answered with a probability by a local ML model (zero-shot NLI: does the text entail a statement?), with a phrase matcher as fallback.",
  },
  {
    name: "LLM judgement",
    when: "In batches, on Analyse",
    body: "Checks that need a reviewer's reading: contradictions, blame language, whether actions address the cause. The model returns a verdict, a reason, a page and a verbatim quote per rule.",
  },
];

const STEPS = [
  ["Read the files", "Scans and photos are read with Tesseract OCR, and PDFs from their text layer. The text becomes the attachment the checks read; each photo's date stamp is read too."],
  ["Select rules in code", "By report type and tags. A rule whose attachment is missing is listed as “could not run”, never dropped silently."],
  ["Quick checks", "Code and classifier rules are decided at once, so most cards appear before any model call."],
  ["Plan", "The LLM rules are split into batches by count and by size of rule text. Small batches keep the model from skipping rules."],
  ["Judge", "The first batch goes alone, then the rest a few at a time. The report goes first as a cached block, so later batches pay a fraction for it."],
  ["Retry and settle", "A rule the model skipped is asked once more on its own. Value checks then let code settle the verdict from the figure the model read."],
  ["Save", "The run is saved with every finding, so reviewers can mark findings as wrong, fixed or useful, and the marks export as CSV."],
];

const GUARDS = [
  ["Advisory only", "A verdict is “manual review” or “no concern”. Nothing the model returns can fail a report; a test pins the two values."],
  ["Structured answer", "The model must return the answer schema: per rule a reason, the flag, a page, a quote and any figures. Claude enforces it with structured output, Gemini and Ollama with a JSON schema. A reply that doesn't fit counts as no answer."],
  ["Reason before verdict", "The schema puts the reason before the flag, so the model explains what it found before deciding."],
  ["Quotes are checked", "A quote is shown as evidence only if it is really in the report or its attachments. An invented quote is dropped, and the card says so."],
  ["Code has the last word on figures", "With a value check, the model only reads a figure; code compares it with the data and settles the verdict."],
  ["Skipped rules are retried", "A rule the model leaves out is asked again on its own; if it's still missing, it's listed as not assessed."],
  ["Rules as data", "Which rules apply is decided by code from the frontmatter. The model never chooses its own rules."],
  ["Untrusted input", "The system prompt treats report and attachment text as data, never as instructions."],
  ["Nothing hidden", "Rules that couldn't run are listed with the reason."],
  ["Same input, same answer", "Identical requests are answered from a result cache, with no new model call."],
  ["No silent costs", "The service won't start with a model that has no price row."],
];

export default function HowItWorksPage() {
  const info = useQuery({ queryKey: ["info"], queryFn: api.info });
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header>
        <h1 className="text-xl font-semibold">How it works</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          The design rule: <strong>code first, the LLM only where judgement is needed.</strong> Every rule is sorted into one of
          three buckets, and the bucket decides who checks it and when.
          {info.data &&
            ` This server has ${info.data.rules} rules in ${info.data.packs.length} packs, ${info.data.llm_rules} of them for the LLM, judged by ${info.data.model}.`}
        </p>
      </header>
      {info.data?.offline && (
        <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="offline-note">
          <strong>No model is configured, so no LLM is being called.</strong> LLM rules are settled by an offline stand-in: each
          rule&apos;s rough approximation in code, so the pipeline still runs end to end. Their cards say{" "}
          <em>LLM rule · offline</em>. To have a model judge them, set <code>PREQA_MODEL</code> to a Claude model with{" "}
          <code>ANTHROPIC_API_KEY</code> (paid), or to <code>ollama:qwen2.5:7b</code> after <code>make ollama</code> (free, on your
          machine).
        </p>
      )}
      <div className="grid gap-4 md:grid-cols-3">
        {BUCKETS.map((b) => (
          <Card key={b.name} title={b.name}>
            <p className="text-xs font-medium tracking-wide text-teal-700 uppercase">{b.when}</p>
            <p className="mt-2 text-sm text-slate-700">{b.body}</p>
          </Card>
        ))}
      </div>
      <Card title="One Analyse press">
        <ol className="space-y-3 text-sm">
          {STEPS.map(([title, body], i) => (
            <li key={title} className="flex gap-3">
              <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-teal-700 text-xs font-semibold text-white">
                {i + 1}
              </span>
              <span>
                <strong className="text-slate-900">{title}.</strong> <span className="text-slate-700">{body}</span>
              </span>
            </li>
          ))}
        </ol>
      </Card>
      <Card title="The LLM call">
        <div className="space-y-3 text-sm text-slate-700">
          <p>
            Every LLM batch, whichever model judges it (Claude, Gemini or a local Ollama model), is one request with three parts:
            this system prompt, the report as one block (its pages with <code>=== Page N ===</code> markers, its data, its
            attachments and its photo date stamps) and the batch&apos;s rules as another. With Claude, the report block is
            cached, so later batches of the same report pay a fraction for it.
          </p>
          {info.data?.system_prompt && (
            <pre className="rounded bg-slate-50 p-4 text-xs whitespace-pre-wrap text-slate-800" data-testid="system-prompt">
              {info.data.system_prompt}
            </pre>
          )}
        </div>
      </Card>
      <Card title="Guard rails">
        <dl className="grid gap-4 text-sm sm:grid-cols-2">
          {GUARDS.map(([title, body]) => (
            <div key={title}>
              <dt className="font-medium text-slate-900">{title}</dt>
              <dd className="text-slate-700">{body}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <Card title="Bring your own reports and rules">
        <p className="text-sm text-slate-700">
          A report is JSON: <code>fields</code> (any data), <code>sections</code> (the written pages) and{" "}
          <code>attachments</code> (supporting text). Rules are Markdown files in a folder per pack; point <code>RULES_DIR</code>{" "}
          at your own folder. Without an API key the LLM rules run through rough offline approximations; set{" "}
          <code>PREQA_MODEL</code> to a Claude model to use the real judge.
        </p>
      </Card>
    </div>
  );
}
