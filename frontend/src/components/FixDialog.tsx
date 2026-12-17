"use client";

import { useEffect, useRef, useState } from "react";
import type { Finding, Report, ReportDetail } from "@/lib/api";
import { BUCKET_LABEL } from "@/lib/format";
import { highlight } from "@/lib/highlight";
import { Button } from "./Button";

type Props = {
  finding: Finding;
  detail: ReportDetail;
  /** Saves the changed report, then analyses it again. */
  onSave: (report: Report, page: number) => Promise<void>;
  /** Opens the full editor, for a fix in the report's data rather than its text. */
  onEditData: () => void;
  onClose: () => void;
};

/** Fix one finding where it was found: the page's text, with what's wrong beside it. */
export function FixDialog({ finding, detail, onSave, onEditData, onClose }: Props) {
  // An LLM finding quotes the report: follow the quote if the pages moved since the run, and say so if it's gone.
  const quoted = finding.bucket === "llm" && finding.evidence ? finding.evidence : null;
  const atNumber = detail.pages.find((p) => p.number === finding.page) ?? null;
  const holds = (p: { body: string }) => quoted !== null && highlight(p.body, quoted).some((piece) => piece.mark);
  // the finding's own page if it holds the quote, else the page that does, else the finding's page as it stands
  const found = quoted && !(atNumber && holds(atNumber)) ? (detail.pages.find(holds) ?? null) : null;
  const page = found ?? atNumber;
  // a quote can come from an attachment, a field or pieces joined with "…", so a miss is a note, not a block
  const unquoted = quoted !== null && page !== null && !holds(page);
  const gone = quoted !== null && finding.page !== null && page === null;
  const [opener] = useState(() => (typeof document === "undefined" ? null : (document.activeElement as HTMLElement)));
  const panel = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  useEffect(() => (textarea.current ?? panel.current)?.focus(), []);
  function close() {
    onClose();
    opener?.focus?.();
  }
  const [body, setBody] = useState(page?.body ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const readsData = finding.bucket !== "llm";
  const changed = page !== null && body !== page.body;

  async function save() {
    if (!page) return;
    setSaving(true);
    setError(null);
    try {
      const report = detail.report;
      await onSave(
        { ...report, sections: report.sections.map((s) => (s.id === page.id ? { ...s, body } : s)) },
        page.number,
      );
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={`Fix ${finding.rule_id}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
      }}
    >
      <div
        ref={panel}
        tabIndex={-1}
        className="flex max-h-full w-full max-w-2xl flex-col rounded-lg bg-white shadow-xl outline-none"
      >
        <header className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h2 className="font-semibold">
            Fix <span className="font-mono text-sm">{finding.rule_id}</span>
          </h2>
          <Button variant="ghost" onClick={close} aria-label="Close">
            ✕
          </Button>
        </header>
        <div className="flex-1 space-y-4 overflow-auto p-5 text-sm">
          <div className="rounded border border-red-200 bg-red-50 p-3 text-red-900" data-testid="fix-problem">
            <p className="font-medium">{finding.message}</p>
            {finding.reason && finding.reason !== finding.message && <p className="mt-1">{finding.reason}</p>}
            {finding.evidence && <p className="mt-1 text-xs italic">“{finding.evidence}”</p>}
          </div>
          {readsData && (
            <p className="rounded bg-slate-50 p-3 text-slate-700" data-testid="fix-reads-data">
              This is a {BUCKET_LABEL[finding.bucket]} check: it reads the report&apos;s data, such as amounts, dates
              and names, so the fix is usually there rather than in the page text.{" "}
              <button type="button" onClick={onEditData} className="font-medium text-teal-700 underline">
                Edit the report&apos;s data
              </button>
            </p>
          )}
          {unquoted && (
            <p className="rounded bg-amber-50 p-3 text-amber-900" data-testid="fix-changed">
              The quote isn&apos;t in this page&apos;s text: it may come from an attachment or the report&apos;s data,
              or the report has changed since this run.
            </p>
          )}
          {page ? (
            <label className="flex flex-col gap-1">
              <span className="font-medium text-slate-800">
                Page {page.number}: {page.title}
              </span>
              <textarea
                aria-label={`Text of ${page.title}`}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                ref={textarea}
                rows={8}
                className="rounded-md border border-slate-300 p-3 text-sm text-slate-900"
              />
              <span className="text-xs text-slate-500">
                Change the text, then save: the report is checked again straight away.
              </span>
            </label>
          ) : gone ? (
            <p className="rounded bg-amber-50 p-3 text-amber-900" data-testid="fix-changed">
              The report has changed since this run: the quoted text is no longer in it. Press Analyse again to see
              whether this finding still applies.
            </p>
          ) : (
            <p className="text-slate-600">
              This finding doesn&apos;t point at a page.{" "}
              {!readsData && (
                <button type="button" onClick={onEditData} className="font-medium text-teal-700 underline">
                  Edit the report
                </button>
              )}
            </p>
          )}
          {error && (
            <p role="alert" className="text-red-700">
              {error}
            </p>
          )}
        </div>
        <footer className="flex justify-end gap-2 border-t border-slate-200 px-5 py-3">
          <Button variant="secondary" onClick={close}>
            Cancel
          </Button>
          {page && (
            <Button onClick={save} loading={saving} disabled={!changed}>
              Save and analyse again
            </Button>
          )}
        </footer>
      </div>
    </div>
  );
}
