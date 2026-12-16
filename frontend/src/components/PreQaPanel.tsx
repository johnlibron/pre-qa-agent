"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type AnalysisState, groupFindings, IDLE, runAnalysis } from "@/lib/analysis";
import { api, type Finding, type Mark } from "@/lib/api";
import { seconds, tokens, usd } from "@/lib/format";
import { Button } from "./Button";
import { ErrorNote } from "./Card";
import { FindingCard } from "./FindingCard";

/** Mount with `key={reportId}` so switching reports starts from a clean panel. */
type Props = { reportId: string; onSelect: (finding: Finding) => void };

export function PreQaPanel({ reportId, onSelect }: Props) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<AnalysisState>(IDLE);
  const [marks, setMarks] = useState<Record<string, Mark>>({});

  const busy = state.phase === "quick" || state.phase === "judging" || state.phase === "saving";

  async function analyse() {
    setMarks({});
    await runAnalysis(api, reportId, setState);
    queryClient.invalidateQueries({ queryKey: ["runs"] });
  }

  async function markFinding(finding: Finding, mark: Mark) {
    if (!state.run) return;
    setMarks((m) => ({ ...m, [finding.rule_id]: mark }));
    await api.feedback(state.run.id, finding.rule_id, mark);
    queryClient.invalidateQueries({ queryKey: ["runs"] });
  }

  const groups = groupFindings(state.findings);
  const cardProps = { onSelect, onMark: state.run ? markFinding : undefined };

  return (
    <aside className="flex flex-col gap-3" aria-label="Pre-QA review">
      <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold text-slate-900">Pre-QA review</h2>
          <Button onClick={analyse} loading={busy}>
            {state.phase === "idle" ? "Analyse" : busy ? "Analysing" : "Analyse again"}
          </Button>
        </div>
        <Status state={state} />
      </div>

      {state.error && <ErrorNote error={new Error(state.error)} />}

      {state.phase !== "idle" && (
        <div className="space-y-4">
          <Group title="Critical" count={groups.critical.length} tone="text-red-700">
            {groups.critical.map((f) => (
              <FindingCard key={f.rule_id} finding={f} mark={marks[f.rule_id]} {...cardProps} />
            ))}
          </Group>
          <Group title="Warnings" count={groups.warning.length} tone="text-amber-700">
            {groups.warning.map((f) => (
              <FindingCard key={f.rule_id} finding={f} mark={marks[f.rule_id]} {...cardProps} />
            ))}
          </Group>
          {state.pending.length > 0 && (
            <p className="flex items-center gap-2 rounded-md border border-dashed border-violet-300 bg-violet-50 px-3 py-2 text-sm text-violet-900">
              <span className="size-3 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />
              The LLM is judging {state.pending.length} more rule{state.pending.length === 1 ? "" : "s"}
            </p>
          )}
          {groups.notRun.length > 0 && (
            <Group title="Checks that could not run" count={groups.notRun.length} tone="text-slate-600">
              {groups.notRun.map((f) => (
                <FindingCard key={f.rule_id} finding={f} {...cardProps} onMark={undefined} />
              ))}
            </Group>
          )}
          {groups.passed.length > 0 && (
            <details className="rounded-md border border-slate-200 bg-white px-3 py-2 text-sm">
              <summary className="cursor-pointer font-medium text-emerald-800">Passed ({groups.passed.length})</summary>
              <ul className="mt-2 space-y-1 text-slate-600">
                {groups.passed.map((f) => (
                  <li key={f.rule_id} data-testid={`finding-${f.rule_id}`} data-status="passed">
                    <span className="font-mono text-xs text-slate-400">{f.rule_id}</span> {f.title}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </aside>
  );
}

function Status({ state }: { state: AnalysisState }) {
  if (state.phase === "idle") {
    return (
      <p className="mt-2 text-sm text-slate-600">
        Code and the text classifier answer first, in a moment. The LLM judges only the rules that need a reading of the report.
      </p>
    );
  }
  const label = {
    quick: "Running code checks…",
    judging: `LLM batches: ${state.batchesDone} of ${state.batchesTotal}`,
    saving: "Saving the run…",
    done: "Done",
    error: "Stopped",
    idle: "",
  }[state.phase];
  return (
    <div className="mt-2 space-y-1 text-xs text-slate-500" aria-live="polite">
      <p data-testid="analysis-status">{label}</p>
      {state.phase === "done" && (
        <p>
          Judged by <span className="font-mono">{state.model}</span> in {seconds(state.durationMs)} ·{" "}
          {tokens(state.inputTokens + state.outputTokens)} tokens · {usd(state.costUsd)}
          {state.cachedBatches > 0 && ` · ${state.cachedBatches} batch${state.cachedBatches === 1 ? "" : "es"} from cache`}
          {state.run?.duplicate && " · same result as the last run"}
        </p>
      )}
    </div>
  );
}

function Group({ title, count, tone, children }: { title: string; count: number; tone: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className={`mb-2 text-sm font-semibold ${tone}`}>
        {title} <span className="font-normal text-slate-500">({count})</span>
      </h3>
      {count === 0 ? <p className="text-sm text-slate-400">None so far.</p> : <ul className="space-y-2">{children}</ul>}
    </section>
  );
}
