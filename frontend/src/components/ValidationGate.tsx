"use client";

import { useState } from "react";
import type { Validation, ValidationOverride } from "@/lib/api";
import { Button } from "./Button";

type Props = {
  validation: Validation;
  reviewer: string;
  onReviewer: (name: string) => void;
  onOverride: (override: ValidationOverride) => void;
  busy: boolean;
};

/** Shown while the report breaks its schema: Analyse waits until it is fixed, or a reviewer overrides. */
export function ValidationGate({ validation, reviewer, onReviewer, onOverride, busy }: Props) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const short = reason.trim().length < validation.override_min_reason;
  const named = reviewer.trim().length >= 2;
  const count = validation.problems.length;

  return (
    <section
      aria-label="Validation"
      data-testid="validation-gate"
      className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
    >
      <h3 className="font-semibold">
        {count} validation {count === 1 ? "problem" : "problems"}: fix the report before it is analysed
      </h3>
      <ul className="mt-2 space-y-0.5">
        {validation.problems.map((p) => (
          <li key={`${p.path}: ${p.message}`}>
            <code className="font-mono text-xs">{p.path}</code> {p.message}
          </li>
        ))}
      </ul>
      {validation.can_override &&
        (open ? (
          <form
            aria-label="Override validation"
            className="mt-3 space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              onOverride({ by: reviewer.trim(), reason: reason.trim() });
              setOpen(false);
            }}
          >
            <label className="flex flex-col gap-1 text-xs font-medium">
              Your name
              <input
                value={reviewer}
                onChange={(e) => onReviewer(e.target.value)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-sm font-normal"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs font-medium">
              Why analyse it anyway?
              <textarea
                maxLength={1000}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                rows={2}
                aria-describedby="validation-override-hint"
                className="rounded border border-slate-300 bg-white px-2 py-1 text-sm font-normal"
              />
            </label>
            <p id="validation-override-hint" className="text-xs text-amber-800">
              At least {validation.override_min_reason} characters. It is saved with the run.
            </p>
            <div className="flex gap-2">
              <Button type="submit" disabled={busy || short || !named}>
                Override and analyse
              </Button>
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <Button className="mt-3" variant="secondary" disabled={busy} onClick={() => setOpen(true)}>
            Override
          </Button>
        ))}
    </section>
  );
}
