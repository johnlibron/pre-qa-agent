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
  /** Override the open blocking findings shown, with one reason; each is recorded on its own. */
  onOverrideAll?: (reason: string, ruleIds: string[]) => Promise<void>;
};

/** The release gate for a saved run: critical findings hold the release until fixed or overridden. */
export function ReleaseGate({ gate, reviewer, onReviewer, onRelease, onOverrideAll }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The open findings as the form first showed them: what is shown and sent, so a refetch can't widen it.
  const [shown, setShown] = useState<string[] | null>(null);
  const [reason, setReason] = useState("");
  const named = reviewer.trim().length >= 2;
  const open = gate.blockers.filter((b) => b.override === null).map((b) => b.rule_id);
  const offerAll = Boolean(onOverrideAll) && gate.state === "blocked" && gate.can_override && open.length >= 2;
  const short = reason.trim().length < gate.override_min_reason;
  if (!offerAll && (shown || reason)) {
    setShown(null);
    setReason("");
  }

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function release() {
    await act(onRelease);
  }

  async function overrideAll() {
    if (!onOverrideAll) return;
    if (await act(() => onOverrideAll(reason.trim(), shown ?? open))) closeAll();
    // Refused (most often the open findings changed): back to the button, reason kept, to look at the new list.
    else setShown(null);
  }

  function closeAll() {
    setShown(null);
    setReason("");
    setError(null);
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
        <p className="mt-1 text-xs">{new Date(gate.released.released_at).toLocaleString()}</p>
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
          <Button onClick={release} loading={busy} disabled={gate.state !== "ready" || !named}>
            Release
          </Button>
          {offerAll && !shown && (
            <button
              type="button"
              disabled={!named}
              onClick={() => setShown(open)}
              className="rounded border border-red-300 bg-white px-2 py-1 text-xs font-medium text-red-800 hover:bg-red-50 disabled:opacity-50"
            >
              Override all ({open.length})
            </button>
          )}
        </div>
      )}
      {(gate.state === "blocked" || gate.state === "ready") && !named && (
        <p className="mt-1 text-xs" data-testid="name-hint">
          Type your name first: releases and overrides are signed with it.
        </p>
      )}
      {offerAll && shown && (
        <form
          aria-label="Override all"
          className="mt-3 space-y-1 rounded border border-red-200 bg-white p-2 text-xs text-slate-800"
          onSubmit={(e) => {
            e.preventDefault();
            void overrideAll();
          }}
        >
          <p>
            Overrides {shown.length} findings, each recorded with this reason:{" "}
            <span className="font-mono">{shown.join(", ")}</span>
          </p>
          <label className="flex flex-col gap-1 font-medium text-slate-700">
            Why is it safe to release with all of them?
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              maxLength={1000}
              className="rounded border border-slate-300 px-2 py-1 font-normal text-slate-900"
            />
          </label>
          <p className="text-slate-500">
            {short
              ? `At least ${gate.override_min_reason} characters (${reason.trim().length} so far).`
              : `Signed as ${reviewer.trim()}.`}
          </p>
          <div className="flex gap-2">
            <button
              type="submit"
              aria-label={`Override all ${shown.length}`}
              disabled={busy || short || !named}
              className="rounded bg-red-700 px-2 py-0.5 font-medium text-white disabled:bg-red-300"
            >
              Override all {shown.length}
            </button>
            <button type="button" onClick={closeAll} className="text-slate-600 underline">
              Cancel
            </button>
          </div>
        </form>
      )}
      {gate.state === "blocked" && (
        <p className="mt-2 text-xs">
          To release: fix the report and press Analyse again, or override each critical finding below with a reason
          {offerAll ? " (or all of them at once)" : ""}.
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
