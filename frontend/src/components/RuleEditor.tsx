"use client";

import { useEffect, useRef, useState } from "react";
import { api, type Compiled, type ReportSummary, type RuleDraft, type RuleTrial } from "@/lib/api";
import { BUCKET_LABEL, humanize, usd } from "@/lib/format";
import { type Bucket, isCompiled, json, list, type RuleForm, switchBucket, toDraft } from "@/lib/rule-form";
import { Button } from "./Button";
import { FindingCard } from "./FindingCard";

type Props = {
  title: string;
  initial: RuleForm;
  editingId: string | null;
  reportTypes: string[];
  packs: string[];
  reports: ReportSummary[];
  onSave: (draft: RuleDraft) => Promise<void>;
  onClose: () => void;
};

const BUCKET_HELP: Record<Bucket, string> = {
  code: "An expression over the report's data decides it, instantly and the same way every time. Use it for amounts, dates, counts and missing fields.",
  text: "An expression with at least one yes/no question (ask) for the text classifier about one piece of free text.",
  llm: "The model reads the report and the rule's body and gives a verdict, a reason and a quote. Use it only when the check needs a reviewer's reading.",
};

const input = "w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm";
const mono = "w-full rounded-md border border-slate-300 p-2 font-mono text-xs";

export function RuleEditor({ title, initial, editingId, reportTypes, packs, reports, onSave, onClose }: Props) {
  const [form, setForm] = useState(initial);
  const latest = useRef(form);
  useEffect(() => {
    latest.current = form;
  }, [form]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [trying, setTrying] = useState(false);
  const [trial, setTrial] = useState<RuleTrial | null>(null);
  const [compiling, setCompiling] = useState(false);
  const [compiled, setCompiled] = useState<Compiled | null>(null);
  const stale = isCompiled(form) && form.compiledBody !== form.body.trim();
  const matching = reports.filter((r) => form.appliesTo.includes(r.type));
  const [reportId, setReportId] = useState(matching[0]?.id ?? "");
  const tryOn = matching.some((r) => r.id === reportId) ? reportId : (matching[0]?.id ?? "");

  const set = (patch: Partial<RuleForm>) => {
    setForm((f) => ({ ...f, ...patch }));
    setTrial(null);
    if ("body" in patch || "appliesTo" in patch || "when" in patch) setCompiled(null);
  };

  function draftOrError(): RuleDraft | null {
    setError(null);
    const result = toDraft(form);
    if ("error" in result) {
      setError(result.error);
      return null;
    }
    return result.draft;
  }

  async function tryIt() {
    const draft = draftOrError();
    if (!draft || !tryOn) return;
    setTrying(true);
    try {
      setTrial(await api.tryRule(draft, tryOn));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTrying(false);
    }
  }

  async function compile() {
    setError(null);
    if (!form.title.trim() || form.body.trim().length < 10 || !form.appliesTo.length) {
      setError("To compile, give the rule a title, a report type and the check in plain words.");
      return;
    }
    setCompiling(true);
    try {
      const tags = list(form.tags);
      const clients = list(form.clients);
      const body = form.body.trim();
      const sent = { types: form.appliesTo.join(), when: form.when };
      const result = await api.compileRule({
        title: form.title.trim(),
        body,
        applies_to: form.appliesTo,
        tags: tags.length ? tags : null,
        clients: clients.length ? clients : null,
        requires: list(form.requires),
      });
      if (latest.current.appliesTo.join() !== sent.types || latest.current.when !== sent.when) {
        setError("The report types or the expression changed while compiling, so the result was dropped. Compile again.");
        return;
      }
      setCompiled(result);
      if (result.bucket !== "llm") {
        setForm((f) => ({
          ...f,
          bucket: result.bucket,
          when: json(result.when),
          wording: f.wording.trim() ? f.wording : result.wording,
          compiledFrom: result.compiled_from,
          compiledBody: body,
          compiledWhen: json(result.when),
        }));
        setTrial(null);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setCompiling(false);
    }
  }

  async function save() {
    const draft = draftOrError();
    if (!draft) return;
    setSaving(true);
    try {
      await onSave(draft);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="flex max-h-full w-full max-w-4xl flex-col rounded-lg bg-white shadow-xl">
        <header className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h2 className="font-semibold">{title}</h2>
          <Button variant="ghost" onClick={onClose} aria-label="Close">
            ✕
          </Button>
        </header>
        <div className="flex-1 space-y-5 overflow-auto p-5 text-sm">
          <fieldset className="space-y-2">
            <legend className="mb-1 font-medium">Who decides it</legend>
            <div className="grid gap-2 sm:grid-cols-3">
              {(["code", "text", "llm"] as const).map((b) => (
                <label
                  key={b}
                  className="flex cursor-pointer gap-2 rounded-md border border-slate-200 p-3 has-checked:border-teal-600 has-checked:bg-teal-50"
                >
                  <input type="radio" name="bucket" checked={form.bucket === b} onChange={() => set(switchBucket(form, b))} />
                  <span>
                    <span className="font-medium">{BUCKET_LABEL[b]}</span>
                    <span className="mt-1 block text-xs text-slate-600">{BUCKET_HELP[b]}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <div className="grid gap-3 sm:grid-cols-[10rem_1fr_9rem]">
            <label className="space-y-1">
              <span className="block font-medium">Rule id</span>
              <input
                className={`${input} font-mono`}
                value={form.id}
                placeholder="ACME-001"
                disabled={editingId !== null}
                onChange={(e) => set({ id: e.target.value.toUpperCase() })}
              />
            </label>
            <label className="space-y-1">
              <span className="block font-medium">Title</span>
              <input className={input} value={form.title} placeholder="What the rule checks, as a statement that should be true" onChange={(e) => set({ title: e.target.value })} />
            </label>
            <label className="space-y-1">
              <span className="block font-medium">Severity</span>
              <select className={input} value={form.severity} onChange={(e) => set({ severity: e.target.value as RuleForm["severity"] })}>
                <option value="critical">Critical</option>
                <option value="warning">Warning</option>
              </select>
            </label>
          </div>

          <label className="block space-y-1">
            <span className="block font-medium">Card text when it flags</span>
            <input className={input} value={form.wording} placeholder="What's wrong, in one sentence a reviewer can act on" onChange={(e) => set({ wording: e.target.value })} />
          </label>

          <fieldset className="space-y-1">
            <legend className="font-medium">Report types it applies to</legend>
            <div className="flex flex-wrap gap-3">
              {reportTypes.map((t) => (
                <label key={t} className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={form.appliesTo.includes(t)}
                    onChange={(e) =>
                      set({ appliesTo: e.target.checked ? [...form.appliesTo, t] : form.appliesTo.filter((x) => x !== t) })
                    }
                  />
                  {humanize(t)}
                </label>
              ))}
            </div>
          </fieldset>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="block font-medium">Pack (folder)</span>
              <input className={`${input} font-mono`} list="rule-packs" value={form.pack} onChange={(e) => set({ pack: e.target.value.toLowerCase() })} />
              <datalist id="rule-packs">
                {packs.map((p) => (
                  <option key={p} value={p} />
                ))}
              </datalist>
            </label>
            <label className="space-y-1">
              <span className="block font-medium">Section the card points at</span>
              <input className={`${input} font-mono`} value={form.section} placeholder="summary" onChange={(e) => set({ section: e.target.value })} />
            </label>
            <label className="space-y-1">
              <span className="block font-medium">Only for reports tagged (optional, comma-separated)</span>
              <input className={input} value={form.tags} placeholder="strata, public-sector" onChange={(e) => set({ tags: e.target.value })} />
            </label>
            <label className="space-y-1">
              <span className="block font-medium">Only for clients (optional, comma-separated)</span>
              <input className={`${input} font-mono`} value={form.clients} placeholder="harbour-mutual" onChange={(e) => set({ clients: e.target.value })} />
            </label>
            <label className="space-y-1">
              <span className="block font-medium">Needs attachments (optional, comma-separated)</span>
              <input className={input} value={form.requires} placeholder="receipts" onChange={(e) => set({ requires: e.target.value })} />
            </label>
          </div>

          {form.bucket !== "llm" ? (
            <label className="block space-y-1">
              <span className="block font-medium">When to flag (JSON expression)</span>
              <span className="block text-xs text-slate-600">
                Paths: <code>$.fields.…</code>, <code>$.sections.&lt;id&gt;</code>, <code>$.attachments.&lt;name&gt;</code>, and{" "}
                <code>@.…</code> for the current item inside <code>any</code>/<code>all</code>. Operators: and, or, not, present, absent,
                eq, ne, gt, gte, lt, lte, in, add, sub, mul, abs, len, sum, min, max, days_between, any, all, contains_any, regex
                {form.bucket === "text" &&
                  ", and ask {text, question, statement, phrases} for the classifier: the ML model tests whether the text entails the statement, and the phrases are its fallback"}.
              </span>
              <textarea aria-label="When to flag" className={`${mono} h-40`} spellCheck={false} value={form.when} onChange={(e) => set({ when: e.target.value })} />
            </label>
          ) : (
            <div className="space-y-3">
              <fieldset className="space-y-1">
                <legend className="font-medium">Value check (optional): the model reads a figure, code decides</legend>
                <div className="grid gap-2 sm:grid-cols-[1fr_1fr_7rem]">
                  <input
                    aria-label="Value label"
                    className={input}
                    placeholder="Label, e.g. Receipts total"
                    value={form.valueCheck.label}
                    onChange={(e) => set({ valueCheck: { ...form.valueCheck, label: e.target.value } })}
                  />
                  <input
                    aria-label="Compare with path"
                    className={`${input} font-mono`}
                    placeholder="$.fields.total_claimed"
                    value={form.valueCheck.path}
                    onChange={(e) => set({ valueCheck: { ...form.valueCheck, path: e.target.value } })}
                  />
                  <input
                    aria-label="Tolerance"
                    className={input}
                    inputMode="decimal"
                    value={form.valueCheck.tolerance}
                    onChange={(e) => set({ valueCheck: { ...form.valueCheck, tolerance: e.target.value } })}
                  />
                </div>
              </fieldset>
              <label className="block space-y-1">
                <span className="block font-medium">Offline approximation (optional JSON, used only when no model is set)</span>
                <span className="block text-xs text-slate-600">
                  <code>flag_when</code>: an expression; <code>evidence</code>: what to quote; <code>values</code>: figures for the value
                  check by label. Without it, the offline stand-in passes the rule.
                </span>
                <textarea aria-label="Offline approximation" className={`${mono} h-28`} spellCheck={false} value={form.offline} onChange={(e) => set({ offline: e.target.value })} />
              </label>
            </div>
          )}

          <label className="block space-y-1">
            <span className="block font-medium">The check in plain words (Markdown)</span>
            <span className="block text-xs text-slate-600">
              {form.bucket === "llm"
                ? "The model reads this, so say what to read, when to flag and when not to."
                : "People read this on the Rules page. Say exactly what the expression checks."}
            </span>
            <textarea aria-label="Rule body" className={`${mono} h-28`} value={form.body} onChange={(e) => set({ body: e.target.value })} />
          </label>

          <section className="space-y-2 rounded-md border border-violet-200 bg-violet-50/60 p-3" aria-label="Compile the rule">
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="secondary" onClick={compile} loading={compiling}>
                Compile from the text
              </Button>
              <span className="text-xs text-slate-600">
                The model turns the plain words above into a “When to flag” expression, using the report&apos;s real fields. Review it,
                try it, then save.
              </span>
            </div>
            {stale && (
              <p className="text-xs font-medium text-amber-800" role="status">
                The text has changed since the expression was compiled from it. Compile again, or check the expression still matches.
              </p>
            )}
            {compiled && (
              <div className="space-y-1 text-xs text-slate-700" data-testid="compiled">
                <p>
                  <strong>{compiled.model}</strong> read it as a <strong>{BUCKET_LABEL[compiled.bucket]}</strong> rule
                  {compiled.attempts > 1 && " (its first answer was rejected and sent back)"}: {compiled.explanation}
                </p>
                {compiled.bucket === "llm" ? (
                  <p>It needs a reader, so keep it as an LLM rule and let the model judge it.</p>
                ) : (
                  <ul className="list-disc pl-5">
                    {compiled.trials.map((t) => (
                      <li key={t.report_id}>
                        {t.title}: <strong>{humanize(t.status)}</strong>
                        {t.reason && ` (${t.reason})`}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </section>

          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.disabled} onChange={(e) => set({ disabled: e.target.checked })} />
            Switched off (kept in the pack, never run)
          </label>

          <section className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3" aria-label="Try the rule">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">Try it on</span>
              <select aria-label="Report to try on" className="rounded border border-slate-300 bg-white px-2 py-1" value={tryOn} onChange={(e) => { setReportId(e.target.value); setTrial(null); }}>
                {matching.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.id} · {r.title}
                  </option>
                ))}
              </select>
              <Button variant="secondary" onClick={tryIt} loading={trying} disabled={!tryOn}>
                Try it
              </Button>
              {!matching.length && <span className="text-xs text-slate-500">Choose a report type that has reports.</span>}
            </div>
            {trial && !trial.applies && <p className="text-slate-600">This rule doesn&apos;t apply to {trial.report_id} (its type, tags or client don&apos;t match).</p>}
            {trial?.finding && (
              <div data-testid="rule-trial">
                <ul>
                  <FindingCard finding={trial.finding} />
                </ul>
                <p className="mt-1 text-xs text-slate-500">
                  {trial.finding.status === "flagged" ? "It would flag this report." : trial.finding.status === "passed" ? "It would pass this report." : "It couldn't run on this report."}{" "}
                  Judged by {trial.model}
                  {trial.cost_usd > 0 && `, cost ${usd(trial.cost_usd)}`}. Nothing was saved.
                </p>
              </div>
            )}
          </section>

          {error && (
            <p role="alert" className="text-red-700">
              {error}
            </p>
          )}
        </div>
        <footer className="flex justify-end gap-2 border-t border-slate-200 px-5 py-3">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} loading={saving}>
            Save rule
          </Button>
        </footer>
      </div>
    </div>
  );
}
