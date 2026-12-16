"use client";

import { useQuery } from "@tanstack/react-query";
import { ErrorNote } from "@/components/Card";
import { api } from "@/lib/api";
import { dateTime, seconds, usd } from "@/lib/format";

export default function RunsPage() {
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs() });
  const marks = runs.data?.flatMap((r) => r.feedback) ?? [];
  const wrong = marks.filter((m) => m.mark === "wrong").length;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Runs</h1>
          <p className="mt-1 text-sm text-slate-600">
            Every Analyse is saved with what the reviewer saw. Marks on findings
            ({marks.length} so far, {wrong} “wrong”) are the data for tuning
            rules and prompts. An identical result to the report&apos;s previous
            run isn&apos;t saved twice.
          </p>
        </div>
        <a
          href={api.exportUrl()}
          className="rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
        >
          Export CSV
        </a>
      </header>
      {runs.error && <ErrorNote error={runs.error} />}
      {runs.data?.length === 0 && (
        <p className="text-sm text-slate-500">
          No runs yet. Open a report and press Analyse.
        </p>
      )}
      {runs.data && runs.data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th className="px-3 py-2 font-medium">When</th>
                <th className="px-3 py-2 font-medium">Report</th>
                <th className="px-3 py-2 font-medium">Judge</th>
                <th className="px-3 py-2 text-right font-medium">Critical</th>
                <th className="px-3 py-2 text-right font-medium">Warnings</th>
                <th className="px-3 py-2 text-right font-medium">Passed</th>
                <th className="px-3 py-2 text-right font-medium">
                  Couldn&apos;t run
                </th>
                <th className="px-3 py-2 text-right font-medium">Time</th>
                <th className="px-3 py-2 text-right font-medium">Cost</th>
                <th className="px-3 py-2 font-medium">Marks</th>
                <th className="px-3 py-2 font-medium">Release</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.data.map((run) => (
                <tr key={run.id}>
                  <td className="px-3 py-2 whitespace-nowrap text-slate-600">
                    {dateTime(run.created_at)}
                  </td>
                  <td className="px-3 py-2">
                    {run.report_title}{" "}
                    <span className="font-mono text-xs text-slate-400">
                      {run.report_id}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{run.model}</td>
                  <td className="px-3 py-2 text-right text-red-700 tabular-nums">
                    {run.flagged_critical}
                  </td>
                  <td className="px-3 py-2 text-right text-amber-700 tabular-nums">
                    {run.flagged_warning}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {run.passed}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {run.not_run}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {seconds(run.duration_ms)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {usd(run.cost_usd)}
                  </td>
                  <td className="px-3 py-2 text-xs text-slate-600">
                    {run.feedback
                      .map((f) => `${f.rule_id} ${f.mark}`)
                      .join(", ") || "—"}
                  </td>
                  <td className="px-3 py-2 text-xs text-slate-600">
                    {run.released ? `Released by ${run.released.by}` : "—"}
                    {run.overrides.length > 0 &&
                      ` · ${run.overrides.length} override${run.overrides.length === 1 ? "" : "s"}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
