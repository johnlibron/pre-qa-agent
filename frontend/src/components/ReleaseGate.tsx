"use client";

import { useState } from "react";
import type { Gate } from "@/lib/api";
import { headline } from "@/lib/gate";
import { Button } from "./Button";

const TONE: Record<Gate["state"], string> = {
  blocked: "border-red-300 bg-red-50 text-red-900",
  ready: "border-emerald-300 bg-emerald-50 text-emerald-900",
  released: "border-teal-300 bg-teal-50 text-teal-900",
  stale: "border-slate-300 bg-slate-50 text-slate-700",
};

type Props = {
  gate: Gate;
  reviewer: string;
  onReviewer: (name: string) => void;
  onRelease: () => Promise<void>;
};

/** The release gate for a saved run: critical findings hold the release until fixed or overridden. */
export function ReleaseGate({ gate, reviewer, onReviewer, onRelease }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const named = reviewer.trim().length >= 2;

  async function release() {
    setBusy(true);
    setError(null);
    try {
      await onRelease();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label="Release gate"
      data-testid="release-gate"
      data-state={gate.state}
      className={`rounded-lg border p-4 text-sm ${TONE[gate.state]}`}
    >
      <h3 className="font-semibold">Release gate</h3>
      <p className="mt-1" aria-live="polite">
        {headline(gate)}
      </p>
      {gate.state === "released" && gate.released && (
        <p className="mt-1 text-xs">
          {new Date(gate.released.released_at).toLocaleString()}
        </p>
      )}
      {(gate.state === "blocked" || gate.state === "ready") && (
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <label className="flex flex-col gap-1 text-xs font-medium">
            Your name
            <input
              value={reviewer}
              onChange={(e) => onReviewer(e.target.value)}
              maxLength={80}
              className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm font-normal text-slate-900"
            />
          </label>
          <Button
            onClick={release}
            loading={busy}
            disabled={gate.state !== "ready" || !named}
          >
            Release
          </Button>
        </div>
      )}
      {gate.state === "blocked" && (
        <p className="mt-2 text-xs">
          Fix the report and analyse again, or override each finding below with
          a reason.
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 text-xs text-red-800">
          {error}
        </p>
      )}
    </section>
  );
}
