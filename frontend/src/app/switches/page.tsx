"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge } from "@/components/Badge";
import { Button } from "@/components/Button";
import { ErrorNote } from "@/components/Card";
import { api, type Switch } from "@/lib/api";
import { humanize } from "@/lib/format";
import { saveReviewer, savedReviewer } from "@/lib/gate";

type Scope = "off" | "all" | "some";

export default function SwitchesPage() {
  const switches = useQuery({ queryKey: ["switches"], queryFn: api.switches });
  const info = useQuery({ queryKey: ["info"], queryFn: api.info });
  const reports = useQuery({ queryKey: ["reports"], queryFn: api.reports });
  const reportTypes = [
    ...new Set([...(info.data?.report_types ?? []), ...(reports.data?.map((r) => r.type) ?? [])]),
  ].sort();
  const [by, setBy] = useState(savedReviewer);

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header>
        <h1 className="text-xl font-semibold">Switches</h1>
        <p className="mt-1 text-sm text-slate-600">
          Turn parts of the app on or off, for every report or only for some report types. Pick a setting, then press
          Save; each change is recorded with your name.
        </p>
        <label className="mt-3 flex max-w-xs flex-col gap-1 text-xs font-medium">
          Your name
          <input
            value={by}
            onChange={(e) => {
              setBy(e.target.value);
              saveReviewer(e.target.value);
            }}
            className="rounded border border-slate-300 bg-white px-2 py-1 text-sm font-normal"
          />
        </label>
      </header>
      {[switches.error, info.error, reports.error].map((e, i) => e && <ErrorNote key={i} error={e} />)}
      <ul className="space-y-3">
        {switches.data?.map((s) => (
          <SwitchRow key={`${s.name}-${s.changed_at}`} item={s} by={by} reportTypes={reportTypes} />
        ))}
      </ul>
    </div>
  );
}

function scopeOf(s: Switch): Scope {
  if (!s.on) return "off";
  return s.report_types ? "some" : "all";
}

function SwitchRow({ item, by, reportTypes }: { item: Switch; by: string; reportTypes: string[] }) {
  const queryClient = useQueryClient();
  const [scope, setScope] = useState<Scope>(scopeOf(item));
  const [types, setTypes] = useState<string[]>(item.report_types ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const changed = scope !== scopeOf(item) || (scope === "some" && types.join() !== (item.report_types ?? []).join());
  const valid = by.trim().length >= 2 && (scope !== "some" || types.length > 0);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.setSwitch(item.name, {
        on: scope !== "off",
        report_types: scope === "some" ? types : null,
        by: by.trim(),
      });
      await Promise.all(
        ["switches", "features", "validation", "gate"].map((key) => queryClient.invalidateQueries({ queryKey: [key] })),
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const state =
    scope === "off"
      ? "Off"
      : scope === "all"
        ? "On for every report"
        : `On for ${types.map(humanize).join(", ") || "…"}`;
  return (
    <li
      className="rounded-md border border-slate-200 bg-white p-4 text-sm shadow-xs"
      data-testid={`switch-${item.name}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-medium text-slate-900">{item.title}</h2>
        <Badge tone={item.on ? "teal" : "slate"}>{scopeOf(item) === "off" ? "off" : "on"}</Badge>
        <span className="font-mono text-xs text-slate-400">{item.name}</span>
      </div>
      <p className="mt-1 text-slate-600">{item.description}</p>
      <fieldset className="mt-3 flex flex-wrap gap-4" aria-label={item.title}>
        {(
          [
            ["off", "Off"],
            ["all", "Every report"],
            ["some", "Only these report types"],
          ] as const
        ).map(([value, label]) => (
          <label key={value} className="flex items-center gap-1.5">
            <input type="radio" name={item.name} checked={scope === value} onChange={() => setScope(value)} />
            {label}
          </label>
        ))}
      </fieldset>
      {scope === "some" && (
        <div className="mt-2 flex flex-wrap gap-3 pl-5">
          {[...new Set([...reportTypes, ...(item.report_types ?? [])])].sort().map((t) => (
            <label key={t} className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={types.includes(t)}
                onChange={(e) => setTypes(e.target.checked ? [...types, t].sort() : types.filter((x) => x !== t))}
              />
              {humanize(t)}
            </label>
          ))}
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button variant="secondary" disabled={!changed || !valid || busy} onClick={save}>
          Save
        </Button>
        {changed && by.trim().length < 2 && (
          <span className="text-xs font-medium text-amber-800">Type your name at the top to save.</span>
        )}
        {changed && scope === "some" && types.length === 0 && (
          <span className="text-xs font-medium text-amber-800">Tick at least one report type.</span>
        )}
        <span className="text-xs text-slate-500" aria-live="polite">
          {changed ? `Will be: ${state}` : `Now: ${state}`}
          {item.changed_by
            ? ` · changed by ${item.changed_by}, ${new Date(item.changed_at!).toLocaleString()}`
            : ` · the default (${item.default ? "on" : "off"})`}
        </span>
      </div>
      {error !== null && <ErrorNote error={error} />}
    </li>
  );
}
