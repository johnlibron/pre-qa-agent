import type { Api, Finding, Gate, Run, ValidationOverride } from "./api";

export type Phase = "idle" | "quick" | "judging" | "saving" | "done" | "error";

export type AnalysisState = {
  phase: Phase;
  findings: Finding[];
  pending: string[];
  batchesDone: number;
  batchesTotal: number;
  model: string | null;
  fallback: string | null; // why the fallback model answered a batch, when it did
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
  cachedBatches: number;
  durationMs: number;
  run: Run | null;
  error: string | null;
};

export const IDLE: AnalysisState = {
  phase: "idle",
  findings: [],
  pending: [],
  batchesDone: 0,
  batchesTotal: 0,
  model: null,
  fallback: null,
  inputTokens: 0,
  outputTokens: 0,
  costUsd: 0,
  cachedBatches: 0,
  durationMs: 0,
  run: null,
  error: null,
};

const STATUS_ORDER = { flagged: 0, not_run: 1, passed: 2 } as const;
const SEVERITY_ORDER = { critical: 0, warning: 1 } as const;

export function sortFindings(findings: Finding[]): Finding[] {
  return [...findings].sort(
    (a, b) =>
      STATUS_ORDER[a.status] - STATUS_ORDER[b.status] ||
      SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] ||
      a.rule_id.localeCompare(b.rule_id),
  );
}

/** A group's count; once anything is overridden, how many still block, how many are overridden, and the rest. */
export function countLabel(findings: Finding[], blockers: Gate["blockers"]): string {
  const blocking = findings.map((f) => blockers.find((b) => b.rule_id === f.rule_id)).filter((b) => b !== undefined);
  const overridden = blocking.filter((b) => b.override).length;
  if (!overridden) return String(findings.length);
  const open = blocking.length - overridden;
  const rest = findings.length - blocking.length;
  return `${open} open, ${overridden} overridden${rest ? `, ${rest} not blocking` : ""}`;
}

export function groupFindings(findings: Finding[]) {
  return {
    critical: findings.filter((f) => f.status === "flagged" && f.severity === "critical"),
    warning: findings.filter((f) => f.status === "flagged" && f.severity === "warning"),
    notRun: findings.filter((f) => f.status === "not_run"),
    passed: findings.filter((f) => f.status === "passed"),
  };
}

/**
 * One Analyse press: quick checks first (code and the text classifier, no model), then the LLM
 * batches: the first on its own, the rest `parallel` at a time. Cards are reported as each step
 * returns. The finished run is saved so reviewers can mark findings.
 */
export async function runAnalysis(
  api: Pick<Api, "quick" | "plan" | "evaluate" | "saveRun">,
  reportId: string,
  onUpdate: (state: AnalysisState) => void,
  {
    parallel = 3,
    now = () => Date.now(),
    validationOverride,
    model,
  }: { parallel?: number; now?: () => number; validationOverride?: ValidationOverride; model?: string } = {},
): Promise<AnalysisState> {
  const started = now();
  let state: AnalysisState = { ...IDLE, phase: "quick" };
  const emit = (patch: Partial<AnalysisState>) => {
    state = { ...state, ...patch, durationMs: now() - started };
    onUpdate(state);
  };
  emit({});

  try {
    const [quick, plan] = await Promise.all([api.quick(reportId, validationOverride), api.plan(reportId, model)]);
    emit({
      phase: plan.batches.length ? "judging" : "saving",
      findings: sortFindings(quick.findings),
      pending: plan.batches.flat(),
      batchesTotal: plan.batches.length,
      model: plan.model,
    });

    const judgeBatch = async (ruleIds: string[]) => {
      const batch = await api.evaluate(reportId, ruleIds, validationOverride, model);
      emit({
        findings: sortFindings([...state.findings, ...batch.findings]),
        pending: state.pending.filter((id) => !ruleIds.includes(id)),
        batchesDone: state.batchesDone + 1,
        // once the fallback has answered, the run is saved under its name
        model: state.fallback && !batch.fallback ? state.model : batch.model,
        fallback: batch.fallback ?? state.fallback,
        inputTokens: state.inputTokens + batch.input_tokens,
        outputTokens: state.outputTokens + batch.output_tokens,
        costUsd: state.costUsd + batch.cost_usd,
        cachedBatches: state.cachedBatches + (batch.cached ? 1 : 0),
      });
    };

    const [first, ...rest] = plan.batches;
    if (first) await judgeBatch(first);
    for (let i = 0; i < rest.length; i += parallel) {
      await Promise.all(rest.slice(i, i + parallel).map(judgeBatch));
    }

    emit({ phase: "saving" });
    const run = await api.saveRun({
      report_id: reportId,
      model: state.model ?? plan.model,
      findings: state.findings,
      checked: quick.checked, // what the checks read when this run began
      input_tokens: state.inputTokens,
      output_tokens: state.outputTokens,
      cost_usd: state.costUsd,
      duration_ms: now() - started,
      validation_override: validationOverride,
    });
    emit({ phase: "done", run });
  } catch (error) {
    emit({
      phase: "error",
      error: error instanceof Error ? error.message : "The analysis failed.",
    });
  }
  return state;
}
