"use client";

import { useState } from "react";
import type { Override } from "@/lib/api";

export type OverrideProps = {
  current: Override | null;
  open: boolean; // the gate still takes changes
  reviewer: string;
  minReason: number;
  onSave: (reason: string) => Promise<void>;
  onWithdraw: () => Promise<void>;
};

/** Release despite one blocking finding: a named reviewer and a written reason, recorded with the run. */
export function OverrideControl({
  ruleId,
  current,
  open,
  reviewer,
  minReason,
  onSave,
  onWithdraw,
}: OverrideProps & { ruleId: string }) {
  const [editing, setEditing] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setEditing(false);
      setReason("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (current) {
    return (
      <div
        className="mt-2 rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900"
        data-testid={`override-${ruleId}`}
      >
        <p>
          <span className="font-semibold">Overridden by {current.by}:</span>{" "}
          {current.reason}
        </p>
        {open && (
          <button
            type="button"
            disabled={busy}
            onClick={() => act(onWithdraw)}
            className="mt-1 underline disabled:opacity-50"
          >
            Withdraw override
          </button>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
    );
  }
  if (!open) return null;
  if (!editing) {
    return (
      <button
        type="button"
        onClick={() => setEditing(true)}
        className="mt-2 rounded border border-red-300 px-2 py-0.5 text-xs font-medium text-red-800 hover:bg-red-50"
      >
        Override
      </button>
    );
  }
  const short = reason.trim().length < minReason;
  const named = reviewer.trim().length >= 2;
  return (
    <form
      className="mt-2 space-y-1 text-xs"
      aria-label={`Override ${ruleId}`}
      onSubmit={(e) => {
        e.preventDefault();
        act(() => onSave(reason.trim()));
      }}
    >
      <label className="flex flex-col gap-1 font-medium text-slate-700">
        Why is it safe to release anyway?
        <textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          rows={2}
          maxLength={1000}
          className="rounded border border-slate-300 px-2 py-1 font-normal text-slate-900"
        />
      </label>
      <p className="text-slate-500">
        {!named
          ? "Enter your name in the release gate first."
          : short
            ? `At least ${minReason} characters (${reason.trim().length} so far).`
            : `Signed as ${reviewer.trim()}.`}
      </p>
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy || short || !named}
          className="rounded bg-red-700 px-2 py-0.5 font-medium text-white disabled:bg-red-300"
        >
          Save override
        </button>
        <button
          type="button"
          onClick={() => setEditing(false)}
          className="text-slate-600 underline"
        >
          Cancel
        </button>
      </div>
      {error && (
        <p role="alert" className="text-red-800">
          {error}
        </p>
      )}
    </form>
  );
}
