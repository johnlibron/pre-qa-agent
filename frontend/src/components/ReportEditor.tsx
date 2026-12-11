"use client";

import { useState } from "react";
import { type Report, ReportSchema } from "@/lib/api";
import { Button } from "./Button";

type Props = {
  initial: Report;
  title: string;
  canReset: boolean;
  onSave: (report: Report) => Promise<void>;
  onReset: () => Promise<void>;
  onClose: () => void;
};

export function ReportEditor({ initial, title, canReset, onSave, onReset, onClose }: Props) {
  const [text, setText] = useState(() => JSON.stringify(initial, null, 2));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    setError(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch (e) {
      setError(`Not valid JSON: ${(e as Error).message}`);
      return;
    }
    const result = ReportSchema.safeParse({ note: "", tags: [], fields: {}, attachments: {}, ...(parsed as object) });
    if (!result.success) {
      setError(result.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; "));
      return;
    }
    setSaving(true);
    try {
      await onSave(result.data);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="flex max-h-full w-full max-w-3xl flex-col rounded-lg bg-white shadow-xl">
        <header className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h2 className="font-semibold">{title}</h2>
          <Button variant="ghost" onClick={onClose} aria-label="Close">
            ✕
          </Button>
        </header>
        <div className="flex-1 overflow-auto p-5">
          <p className="mb-2 text-sm text-slate-600">
            Edit the report as JSON: <code>fields</code> are read by code rules, <code>sections</code> are the pages, and{" "}
            <code>attachments</code> are supporting documents. Change the <code>id</code> to save it as a new report.
          </p>
          <textarea
            aria-label="Report JSON"
            value={text}
            onChange={(e) => setText(e.target.value)}
            spellCheck={false}
            className="h-[55vh] w-full rounded-md border border-slate-300 p-3 font-mono text-xs"
          />
          {error && (
            <p role="alert" className="mt-2 text-sm text-red-700">
              {error}
            </p>
          )}
        </div>
        <footer className="flex justify-between gap-2 border-t border-slate-200 px-5 py-3">
          <Button
            variant="secondary"
            disabled={!canReset}
            onClick={async () => {
              await onReset();
              onClose();
            }}
          >
            Undo my changes
          </Button>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button onClick={save} loading={saving}>
              Save
            </Button>
          </div>
        </footer>
      </div>
    </div>
  );
}
