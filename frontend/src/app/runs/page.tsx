"use client";

import { useQuery } from "@tanstack/react-query";
import { ErrorNote } from "@/components/Card";
import { api, type Feedback } from "@/lib/api";
import { dateTime, seconds, usd } from "@/lib/format";

/** Each finding's latest mark: a reviewer who changed their mind is counted once, as they left it. */
function latestMarks(feedback: Feedback[]) {
  const latest = new Map<string, Feedback>();
  for (const f of [...feedback].sort((a, b) => a.created_at.localeCompare(b.created_at))) latest.set(f.rule_id, f);
  return [...latest.values()].sort((a, b) => a.rule_id.localeCompare(b.rule_id));
}

const MARK_TONE: Record<Feedback["mark"], string> = {
  useful: "bg-teal-50 text-teal-800",
  fixed: "bg-sky-50 text-sky-800",
  wrong: "bg-red-50 text-red-800",
};

export default function RunsPage() {
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs() });
  const marks = runs.data?.flatMap((r) => latestMarks(r.feedback)) ?? [];
  const wrong = marks.filter((m) => m.mark === "wrong").length;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Runs</h1>
          <p className="mt-1 text-sm text-slate-600">
            Every time someone presses Analyse, the result is saved here, newest first. The marks reviewers leave on
            findings (Useful, Fixed it, Wrong: {marks.length} so far, {wrong} “wrong”) show which rules need tuning.
            Export CSV downloads every finding with its mark.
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
        <p className="text-sm text-slate-500">No runs yet. Open a report and press Analyse.</p>
      )}
      {runs.data && runs.data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500">
              <tr>
                <th className="px-3 py-2 font-medium">When</th>
                <th className="px-3 py-2 font-medium">Report</th>
                <th className="px-3 py-2 font-medium">Model</th>
                <th className="px-3 py-2 text-right font-medium">Critical</th>
                <th className="px-3 py-2 text-right font-medium">Warnings</th>
                <th className="px-3 py-2 text-right font-medium">Passed</th>
                <th className="px-3 py-2 text-right font-medium">Couldn&apos;t run</th>
                <th className="px-3 py-2 text-right font-medium">Time</th>
                <th className="px-3 py-2 text-right font-medium">Cost</th>
                <th className="px-3 py-2 font-medium">Marks</th>
                <th className="px-3 py-2 font-medium">Release</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.data.map((run) => (
                <tr key={run.id}>
                  <td className="px-3 py-2 whitespace-nowrap text-slate-600">{dateTime(run.created_at)}</td>
                  <td className="px-3 py-2">
                    {run.report_title} <span className="font-mono text-xs text-slate-400">{run.report_id}</span>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{run.model}</td>
                  <td className="px-3 py-2 text-right text-red-700 tabular-nums">{run.flagged_critical}</td>
                  <td className="px-3 py-2 text-right text-amber-700 tabular-nums">{run.flagged_warning}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{run.passed}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{run.not_run}</td>
                  <td className="px-3 py-2 text-right whitespace-nowrap tabular-nums">{seconds(run.duration_ms)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{usd(run.cost_usd)}</td>
                  <td className="px-3 py-2 text-xs text-slate-600">
                    {run.feedback.length === 0 ? (
                      "—"
                    ) : (
                      <ul className="flex flex-col gap-0.5">
                        {latestMarks(run.feedback).map((f) => (
                          <li key={f.rule_id} className={`w-fit rounded px-1.5 whitespace-nowrap ${MARK_TONE[f.mark]}`}>
                            <span className="font-mono">{f.rule_id}</span> {f.mark}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="px-3 py-2 text-xs text-slate-600">
                    {run.released ? `Released by ${run.released.by}` : "Not released"}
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
