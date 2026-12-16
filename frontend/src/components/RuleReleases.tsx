"use client";

import { useState } from "react";
import type { ReleaseGateResult, RuleChange, RuleRelease } from "@/lib/api";
import { Badge } from "./Badge";
import { Button } from "./Button";

const CHANGE_TONE = { added: "teal", changed: "amber", deleted: "red" } as const;

type Props = {
  live: number;
  pending: RuleChange[];
  releases: RuleRelease[];
  reviewer: string;
  onReviewer: (name: string) => void;
  onCheck: () => Promise<ReleaseGateResult>;
  onPublish: (note: string) => Promise<{ release: RuleRelease | null; gate: ReleaseGateResult }>;
  onRollBack: (id: number) => Promise<void>;
  onDiscard: () => Promise<void>;
};

/** Unreleased rule edits, the gate a release must pass, and the release history with roll back. */
export function RuleReleases({
  live,
  pending,
  releases,
  reviewer,
  onReviewer,
  onCheck,
  onPublish,
  onRollBack,
  onDiscard,
}: Props) {
  const [note, setNote] = useState("");
  // A gate result belongs to the edits it checked: it's shown only while they're unchanged.
  const edits = JSON.stringify(pending);
  const [result, setResult] = useState<{ gate: ReleaseGateResult; edits: string } | null>(null);
  const gate = result && result.edits === edits ? result.gate : null;
  const setGate = (checked: ReleaseGateResult | null, after = edits) =>
    setResult(checked && { gate: checked, edits: after });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const named = reviewer.trim().length >= 2;

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label="Rule releases"
      data-testid="rule-releases"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 text-sm shadow-xs"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">Releases</h2>
        <span className="text-xs text-slate-500">Analysis uses release {live}</span>
      </div>
      {pending.length === 0 ? (
        <p className="text-slate-600">
          No unreleased changes. Edits you save here wait as drafts until you publish a release.
        </p>
      ) : (
        <>
          <p className="text-slate-700">
            {pending.length} unreleased {pending.length === 1 ? "change" : "changes"}. They aren&apos;t used by Analyse
            until a release passes the gate.
          </p>
          <ul className="space-y-1" aria-label="Unreleased changes">
            {pending.map((c) => (
              <li key={c.rule_id} className="flex items-center gap-2">
                <Badge tone={CHANGE_TONE[c.kind]}>{c.kind}</Badge>
                <span className="font-mono text-xs text-slate-500">{c.rule_id}</span>
                <span>{c.title}</span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-xs font-medium">
              Your name
              <input
                value={reviewer}
                onChange={(e) => onReviewer(e.target.value)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-sm font-normal"
              />
            </label>
            <label className="flex flex-1 flex-col gap-1 text-xs font-medium">
              What changed (optional)
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-sm font-normal"
              />
            </label>
            <Button variant="secondary" disabled={busy} onClick={() => run(async () => setGate(await onCheck()))}>
              Check
            </Button>
            <Button
              disabled={busy || !named}
              onClick={() =>
                run(async () => {
                  const outcome = await onPublish(note);
                  setGate(outcome.gate, outcome.release ? "[]" : edits);
                  if (outcome.release) setNote("");
                })
              }
            >
              Publish release
            </Button>
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  setGate(null);
                  await onDiscard();
                })
              }
            >
              Discard changes
            </Button>
          </div>
        </>
      )}
      {error && (
        <p className="text-red-700" role="alert">
          {error}
        </p>
      )}
      {gate && <GateReport gate={gate} />}
      <details>
        <summary className="cursor-pointer text-xs text-slate-500">History ({releases.length})</summary>
        <ol className="mt-2 space-y-2" aria-label="Release history">
          {releases.map((r) => (
            <li key={r.id} data-testid={`release-${r.id}`} className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-medium">Release {r.id}</span>
              {r.id === live && <Badge tone="teal">live</Badge>}
              <span className="text-slate-500">
                {r.kind === "rollback" ? "Rolled back" : r.kind === "initial" ? "Start-up" : "Published"} by {r.by},{" "}
                {new Date(r.created_at).toLocaleString()} · {r.rules} custom {r.rules === 1 ? "rule" : "rules"}
              </span>
              {r.note && <span className="text-slate-700">“{r.note}”</span>}
              {r.changes.length > 0 && (
                <span className="text-slate-500">{r.changes.map((c) => `${c.rule_id} ${c.kind}`).join(", ")}</span>
              )}
              {r.id !== live && (
                <Button
                  variant="ghost"
                  disabled={busy || !named || pending.length > 0}
                  title={pending.length > 0 ? "Publish or discard the unreleased changes first" : undefined}
                  onClick={() => run(() => onRollBack(r.id))}
                >
                  Roll back to this
                </Button>
              )}
            </li>
          ))}
        </ol>
      </details>
    </section>
  );
}

function GateReport({ gate }: { gate: ReleaseGateResult }) {
  return (
    <div
      data-testid="release-gate-result"
      data-passed={gate.passed}
      className={`rounded border p-3 ${gate.passed ? "border-emerald-300 bg-emerald-50" : "border-red-300 bg-red-50"}`}
    >
      <p className="font-medium" aria-live="polite">
        {gate.passed ? "The gate passed." : "The gate refused this release. Nothing changed."}
      </p>
      <ul className="mt-2 space-y-1">
        {gate.checks.map((c) => (
          <li key={c.name}>
            <span className={c.passed ? "text-emerald-800" : "text-red-800"}>
              {c.passed ? "✓" : "✗"} {c.name}
            </span>
            {c.details.map((d) => (
              <p key={d} className="ml-5 text-red-800">
                {d}
              </p>
            ))}
            {c.notes.map((n) => (
              <p key={n} className="ml-5 text-xs text-slate-600">
                {n}
              </p>
            ))}
          </li>
        ))}
      </ul>
    </div>
  );
}
