import { type Api, ApiError, type Checked, type Finding, type Gate, type Run, type ValidationOverride } from "./api";

/** offline: the API couldn't be reached, so the code checks ran on this device and nothing was saved. */
export type Phase = "idle" | "quick" | "judging" | "saving" | "done" | "error" | "offline";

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
  /** Batches the model didn't answer: their rules are could-not-run cards until Retry the rest. */
  failed: string[][];
  /** What a retry needs: the plan's could-not-run cards, what the checks read, and the options of the press. */
  waiting: Finding[];
  checked: Checked | null;
  options: AnalysisOptions;
  /** For a result checked in the browser: when the rules it used were kept. */
  rulesFrom: string | null;
};

/** The code and text checks run in the browser, and when the rules they used were kept. */
export type OfflineResult = { findings: Finding[]; rulesFrom: string };

export type AnalysisOptions = { validationOverride?: ValidationOverride; model?: string };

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
  failed: [],
  waiting: [],
  checked: null,
  options: {},
  rulesFrom: null,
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
 * What a check of the same report changed, against the findings shown before it. Only a rule with a
 * result both times (flagged or passed) can be fixed, new or unchanged: one without a result before
 * (it couldn't run, or wasn't checked, as the model rules aren't in the browser) is a first check, and one
 * with a result before but missing now is no longer checked.
 */
export type Changes = {
  fixed: Finding[]; // flagged before, passed now
  added: Finding[]; // passed before, flagged now
  stillFlagged: Finding[];
  uncheckable: Finding[]; // checked before, couldn't run now
  firstCheck: Finding[]; // a result now, none before
  gone: Finding[]; // a result before, missing now
  unchanged: number;
};

export function compareFindings(before: Finding[], after: Finding[]): Changes {
  const was = new Map(before.map((f) => [f.rule_id, f.status]));
  const now = new Set(after.map((f) => f.rule_id));
  const changes: Changes = {
    fixed: [],
    added: [],
    stillFlagged: [],
    uncheckable: [],
    firstCheck: [],
    gone: [],
    unchanged: 0,
  };
  for (const f of after) {
    const old = was.get(f.rule_id);
    const hadResult = old === "flagged" || old === "passed";
    if (!hadResult) {
      if (f.status === "not_run") changes.unchanged += 1;
      else changes.firstCheck.push(f);
    } else if (f.status === "not_run") changes.uncheckable.push(f);
    else if (old === "flagged") (f.status === "flagged" ? changes.stillFlagged : changes.fixed).push(f);
    else if (f.status === "flagged") changes.added.push(f);
    else changes.unchanged += 1;
  }
  changes.gone = before.filter((f) => (f.status === "flagged" || f.status === "passed") && !now.has(f.rule_id));
  return changes;
}

type Clock = { parallel?: number; now?: () => number };
type JudgeApi = Pick<Api, "evaluate" | "saveRun">;

/**
 * One Analyse press: quick checks first (code and the text classifier, no model), then the LLM
 * batches: the first on its own, the rest `parallel` at a time. Cards are reported as each step
 * returns. A batch the model doesn't answer leaves could-not-run cards for its rules, for Retry the
 * rest; if no batch is answered, nothing is saved. The finished run is saved so reviewers can mark findings.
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
    offline,
  }: Clock & AnalysisOptions & { offline?: () => OfflineResult | null } = {},
): Promise<AnalysisState> {
  const started = now();
  const options = { validationOverride, model };
  let state: AnalysisState = { ...IDLE, phase: "quick", options };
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
      waiting: plan.waiting,
      checked: quick.checked,
    });
    return await judgeAndSave(api, reportId, plan.batches, () => state, emit, { parallel, now, started });
  } catch (error) {
    // only when nothing came back: a drop after the model answered keeps its findings and shows the error
    const unreachable = error instanceof ApiError && error.status === 0 && state.phase === "quick";
    let local: OfflineResult | null = null;
    try {
      local = unreachable && offline ? offline() : null;
    } catch {
      local = null; // the browser couldn't run them either: show the API's error
    }
    if (local) {
      emit({ ...IDLE, phase: "offline", findings: sortFindings(local.findings), rulesFrom: local.rulesFrom, options });
      return state;
    }
    emit({ phase: "error", error: error instanceof Error ? error.message : "The analysis failed." });
    return state;
  }
}

/** Retry the rest: send only the batches the model didn't answer, then save the completed run. */
export async function retryFailed(
  api: JudgeApi,
  reportId: string,
  previous: AnalysisState,
  onUpdate: (state: AnalysisState) => void,
  { parallel = 3, now = () => Date.now() }: Clock = {},
): Promise<AnalysisState> {
  const retryStarted = now();
  const started = retryStarted - previous.durationMs;
  const retrying = new Set(previous.failed.flat());
  let state: AnalysisState = {
    ...previous,
    phase: "judging",
    findings: previous.findings.filter((f) => !retrying.has(f.rule_id)),
    pending: [...retrying],
    failed: [],
    batchesDone: previous.batchesDone, // a failed batch was never counted
    run: null,
    error: null,
  };
  const emit = (patch: Partial<AnalysisState>) => {
    state = { ...state, ...patch, durationMs: now() - started };
    onUpdate(state);
  };
  // the retry got nowhere: back to the saved run and Retry the rest, with what went wrong
  const restore = (patch: Partial<AnalysisState>) => {
    state = { ...previous, ...patch };
    onUpdate(state);
    return state;
  };
  emit({});
  try {
    const spent = {
      input: previous.inputTokens,
      output: previous.outputTokens,
      cost: previous.costUsd,
      since: retryStarted,
    };
    const after = await judgeAndSave(api, reportId, previous.failed, () => state, emit, {
      parallel,
      now,
      started,
      spent,
    });
    if (after.phase !== "error" || after.failed.length !== previous.failed.length) return after;
    const reasons = new Map(after.findings.map((f) => [f.rule_id, f.reason]));
    return restore({
      error: null, // what went wrong this time is on the cards
      findings: previous.findings.map((f) =>
        retrying.has(f.rule_id) ? { ...f, reason: reasons.get(f.rule_id) ?? f.reason } : f,
      ),
    });
  } catch (error) {
    return restore({ error: error instanceof Error ? error.message : "The run couldn't be saved." });
  }
}

async function judgeAndSave(
  api: JudgeApi,
  reportId: string,
  batches: string[][],
  current: () => AnalysisState,
  emit: (patch: Partial<AnalysisState>) => void,
  {
    parallel,
    now,
    started,
    spent = { input: 0, output: 0, cost: 0, since: started },
  }: {
    parallel: number;
    now: () => number;
    started: number;
    /** What an earlier run already saved, so a retried run records only its own spend. */
    spent?: { input: number; output: number; cost: number; since: number };
  },
): Promise<AnalysisState> {
  const { validationOverride, model } = current().options;
  let lastError = "";
  const judgeBatch = async (ruleIds: string[]) => {
    try {
      const batch = await api.evaluate(reportId, ruleIds, validationOverride, model);
      const state = current();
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
    } catch (error) {
      lastError = error instanceof Error ? error.message : "The model didn't answer.";
      const state = current();
      const reason = `The model didn't answer: ${lastError} Press Retry the rest to check it again.`;
      const cards = state.waiting.filter((f) => ruleIds.includes(f.rule_id)).map((f) => ({ ...f, reason }));
      emit({
        findings: sortFindings([...state.findings, ...cards]),
        pending: state.pending.filter((id) => !ruleIds.includes(id)),
        failed: [...state.failed, ruleIds],
      });
    }
  };

  const [first, ...rest] = batches;
  if (first) await judgeBatch(first);
  for (let i = 0; i < rest.length; i += parallel) {
    await Promise.all(rest.slice(i, i + parallel).map(judgeBatch));
  }
  if (batches.length && current().failed.length === batches.length) {
    emit({ phase: "error", error: lastError });
    return current();
  }

  emit({ phase: "saving" });
  const state = current();
  const run = await api.saveRun({
    report_id: reportId,
    model: state.model ?? "",
    findings: state.findings,
    checked: state.checked as Checked, // what the checks read when this run began (set before any batch)
    input_tokens: state.inputTokens - spent.input,
    output_tokens: state.outputTokens - spent.output,
    cost_usd: state.costUsd - spent.cost,
    duration_ms: now() - spent.since,
    validation_override: validationOverride,
  });
  emit({ phase: "done", run });
  return current();
}
