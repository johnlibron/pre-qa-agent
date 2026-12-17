"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import {
  type AnalysisState,
  compareFindings,
  countLabel,
  groupFindings,
  IDLE,
  retryFailed,
  runAnalysis,
} from "@/lib/analysis";
import {
  api,
  type Finding,
  type Gate,
  type Mark,
  type Report,
  type ReportDetail,
  type ValidationOverride,
} from "@/lib/api";
import { canChange, saveModel, savedModel, saveReviewer, savedReviewer } from "@/lib/gate";
import { seconds, tokens, usd } from "@/lib/format";
import { keepRules, keptRules, offlineChecks } from "@/lib/offline";
import { Button } from "./Button";
import { ErrorNote } from "./Card";
import { FindingCard } from "./FindingCard";
import { FixDialog } from "./FixDialog";
import type { OverrideProps } from "./OverrideControl";
import { ReleaseGate } from "./ReleaseGate";
import { ValidationGate } from "./ValidationGate";

/** Mount with `key={reportId}` so switching reports starts from a clean panel. */
type Props = {
  reportId: string;
  onSelect: (finding: Finding) => void;
  /** Open the full report editor, for a fix in the report's data. */
  onEditReport?: () => void;
};

export function PreQaPanel({ reportId, onSelect, onEditReport }: Props) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<AnalysisState>(IDLE);
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  // read lazily: the name field only shows once a run is saved, so the server render never has it
  const [reviewer, setReviewer] = useState(savedReviewer);

  const runId = state.phase === "done" ? state.run?.id : undefined;
  const gateQuery = useQuery({
    queryKey: ["gate", runId],
    queryFn: () => api.gate(runId!),
    enabled: Boolean(runId),
    // the report, its files or the rules can change in another tab: never show an old Ready
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const gate = gateQuery.data;
  const validationQuery = useQuery({
    queryKey: ["validation", reportId],
    queryFn: () => api.validation(reportId),
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const validation = validationQuery.data;
  const features = useQuery({
    queryKey: ["features", reportId],
    queryFn: () => api.features(reportId),
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const models = features.data?.models ?? [];
  const switchedOff = features.data?.pre_qa === false;
  const [chosen, setChosen] = useState<string | undefined>();
  // A choice the API no longer offers falls back to the saved one, then the default.
  const model = chosen && models.includes(chosen) ? chosen : savedModel(models);
  function chooseModel(name: string) {
    setChosen(name);
    saveModel(name);
  }
  const invalid = validation !== undefined && !validation.valid;

  function changeReviewer(name: string) {
    setReviewer(name);
    saveReviewer(name);
  }

  function setGate(next: Gate) {
    queryClient.setQueryData(["gate", next.run_id], next);
    queryClient.invalidateQueries({ queryKey: ["runs"] });
  }

  /** A refused write means the gate moved under us (stale, released elsewhere): show it as it is now. */
  async function gateWrite(write: () => Promise<Gate>) {
    try {
      setGate(await write());
    } catch (error) {
      queryClient.invalidateQueries({ queryKey: ["gate"] });
      throw error;
    }
  }

  function overrideFor(finding: Finding): OverrideProps | undefined {
    const blocker = gate?.blockers.find((b) => b.rule_id === finding.rule_id);
    if (!gate || !blocker) return undefined;
    return {
      current: blocker.override,
      open: canChange(gate) && gate.can_override,
      reviewer,
      minReason: gate.override_min_reason,
      onSave: (reason) =>
        gateWrite(() =>
          api.override(gate.run_id, {
            rule_id: finding.rule_id,
            by: reviewer.trim(),
            reason,
          }),
        ),
      onWithdraw: () => gateWrite(() => api.withdrawOverride(gate.run_id, finding.rule_id)),
    };
  }

  const busy = state.phase === "quick" || state.phase === "judging" || state.phase === "saving";

  // the live rules, kept on this device so the code checks can still run when the API can't be reached
  const liveRules = useQuery({ queryKey: ["rules", "live"], queryFn: () => api.rules() });
  useEffect(() => {
    if (liveRules.data) keepRules(liveRules.data);
  }, [liveRules.data]);

  function checkOffline() {
    const kept = keptRules();
    const report = queryClient.getQueryData<ReportDetail>(["report", reportId]);
    if (!kept || !report || !Object.keys(report.record).length) return null;
    return { findings: offlineChecks(kept.rules, report), rulesFrom: kept.savedAt };
  }

  // the findings shown before the last Analyse, to say what it changed
  const [previous, setPrevious] = useState<{ findings: Finding[]; model: string | null } | null>(null);

  async function analyse(validationOverride?: ValidationOverride) {
    setMarks({});
    if (state.phase === "done") setPrevious({ findings: state.findings, model: state.model });
    if (state.phase === "offline") setPrevious({ findings: state.findings, model: null }); // no model judged it
    await runAnalysis(api, reportId, setState, { validationOverride, model, offline: checkOffline });
    queryClient.invalidateQueries({ queryKey: ["runs"] });
  }

  async function retryRest() {
    setMarks({});
    await retryFailed(api, reportId, state, setState);
    queryClient.invalidateQueries({ queryKey: ["runs"] });
  }
  const unanswered = state.failed.flat();
  const unansweredReason = state.findings.find((f) => unanswered.includes(f.rule_id))?.reason ?? "";

  async function markFinding(finding: Finding, mark: Mark) {
    if (!state.run) return;
    setMarks((m) => ({ ...m, [finding.rule_id]: mark }));
    await api.feedback(state.run.id, finding.rule_id, mark);
    queryClient.invalidateQueries({ queryKey: ["runs"] });
  }

  const [fixing, setFixing] = useState<Finding | null>(null);
  const detail = useQuery({ queryKey: ["report", reportId], queryFn: () => api.report(reportId) });

  async function saveFix(report: Report, page: number) {
    const saved = await api.saveReport(report);
    queryClient.setQueryData(["report", saved.report.id], saved);
    await Promise.all(["reports", "gate"].map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
    setFixing(null);
    onSelect({ ...(fixing as Finding), page, evidence: "" });
    // a fix that breaks the report's schema is saved, but the validation gate explains it instead of Analyse failing
    const valid = await queryClient
      .fetchQuery({ queryKey: ["validation", reportId], queryFn: () => api.validation(reportId), staleTime: 0 })
      .then((check) => check.valid)
      .catch(() => true); // can't tell: analyse, and its own error shows if the API refuses
    if (valid) await analyse();
  }

  const groups = groupFindings(state.findings);
  const offline = state.phase === "offline";
  const cardProps = {
    onSelect,
    onMark: state.run ? markFinding : undefined,
    onFix: busy || offline ? undefined : setFixing, // a fix is saved through the API
  };

  return (
    <aside className="flex flex-col gap-3" aria-label="Pre-QA review">
      <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold text-slate-900">Pre-QA review</h2>
          {models.length > 1 && (
            <label className="ml-auto flex items-center gap-1 text-xs text-slate-600">
              Model
              <select
                value={model ?? models[0]}
                onChange={(e) => chooseModel(e.target.value)}
                disabled={busy}
                className="rounded border border-slate-300 bg-white px-1.5 py-1 text-xs"
              >
                {models.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
          )}
          <Button
            onClick={() => analyse()}
            loading={busy}
            disabled={
              invalid ||
              switchedOff ||
              (validation === undefined && !validationQuery.error) ||
              (features.data === undefined && !features.error) // until then the models offered aren't known
            }
            title={invalid ? "Fix the validation problems first, or override" : undefined}
          >
            {state.phase === "idle" ? "Analyse" : busy ? "Analysing" : "Analyse again"}
          </Button>
        </div>
        {switchedOff ? (
          <p className="mt-2 text-sm text-slate-600" data-testid="pre-qa-off">
            Pre-QA is switched off for this kind of report. It can be turned on from the Switches page.
          </p>
        ) : (
          <>
            <Status state={state} />
            {/* always on the page, so a screen reader announces the note when it fills in */}
            <div role="status" aria-live="polite" data-testid="changes-region">
              {previous && (state.phase === "done" || state.phase === "offline") && (
                <ChangesNote
                  before={previous.findings}
                  after={state.findings}
                  models={[previous.model, state.phase === "done" ? state.model : null]}
                  inBrowser={state.phase === "offline"}
                />
              )}
            </div>
          </>
        )}
        {state.run?.validation_override && (
          <p className="mt-2 text-xs text-amber-800" data-testid="validation-override">
            Analysed despite {state.run.validation_override.problems.length} validation problem
            {state.run.validation_override.problems.length === 1 ? "" : "s"}: overridden by{" "}
            {state.run.validation_override.by}: {state.run.validation_override.reason}
          </p>
        )}
      </div>
      {features.error && <ErrorNote error={features.error} />}
      {invalid && !switchedOff && (
        <ValidationGate
          validation={validation}
          reviewer={reviewer}
          onReviewer={changeReviewer}
          busy={busy}
          onOverride={(override) => analyse(override)}
        />
      )}
      {validationQuery.error && <ErrorNote error={validationQuery.error} />}

      {state.error && <ErrorNote error={new Error(state.error)} />}
      {state.phase === "done" && unanswered.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"
          data-testid="retry-rest"
        >
          <p className="flex-1">
            <strong>
              {unanswered.length} {unanswered.length === 1 ? "rule" : "rules"} could not be checked.
            </strong>{" "}
            {unansweredReason.replace(" Press Retry the rest to check it again.", "")} They&apos;re under Checks that
            could not run, and a critical one holds the release until it&apos;s checked.
          </p>
          <Button variant="secondary" onClick={retryRest}>
            Retry the rest
          </Button>
        </div>
      )}
      {gate && (
        <ReleaseGate
          gate={gate}
          reviewer={reviewer}
          onReviewer={changeReviewer}
          onRelease={() => gateWrite(() => api.release(gate.run_id, reviewer.trim()))}
          onOverrideAll={(reason, ruleIds) =>
            gateWrite(() => api.overrideAll(gate.run_id, { by: reviewer.trim(), reason, rule_ids: ruleIds }))
          }
        />
      )}
      {gateQuery.error && <ErrorNote error={gateQuery.error} />}

      {state.phase !== "idle" && (
        <div className="space-y-4">
          <Group
            title="Critical"
            hint="Each one holds the release until it's fixed or overridden."
            count={groups.critical.length}
            label={countLabel(groups.critical, gate?.blockers ?? [])}
            tone="text-red-700"
          >
            {groups.critical.map((f) => (
              <FindingCard
                key={f.rule_id}
                finding={f}
                mark={marks[f.rule_id]}
                {...cardProps}
                override={overrideFor(f)}
              />
            ))}
          </Group>
          <Group
            title="Warnings"
            hint="Worth a look; they don't hold the release."
            count={groups.warning.length}
            tone="text-amber-700"
          >
            {groups.warning.map((f) => (
              <FindingCard key={f.rule_id} finding={f} mark={marks[f.rule_id]} {...cardProps} />
            ))}
          </Group>
          {state.pending.length > 0 && (
            <p className="flex items-center gap-2 rounded-md border border-dashed border-violet-300 bg-violet-50 px-3 py-2 text-sm text-violet-900">
              <span
                className="size-3 animate-spin rounded-full border-2 border-current border-t-transparent"
                aria-hidden
              />
              The LLM is judging {state.pending.length} more rule
              {state.pending.length === 1 ? "" : "s"}
            </p>
          )}
          {groups.notRun.length > 0 && (
            <Group
              title="Checks that could not run"
              hint="These rules need something the report doesn't have yet, or the model didn't answer. Each card says why: add what's missing under Attachments and photos, then press Analyse again."
              count={groups.notRun.length}
              label={countLabel(groups.notRun, gate?.blockers ?? [])}
              tone="text-slate-600"
            >
              {groups.notRun.map((f) => (
                <FindingCard key={f.rule_id} finding={f} {...cardProps} onMark={undefined} override={overrideFor(f)} />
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
      {fixing && detail.data && (
        <FixDialog
          finding={fixing}
          detail={detail.data}
          onSave={saveFix}
          onEditData={() => {
            setFixing(null);
            onEditReport?.();
          }}
          onClose={() => setFixing(null)}
        />
      )}
    </aside>
  );
}

function Status({ state }: { state: AnalysisState }) {
  if (state.phase === "idle") {
    return (
      <p className="mt-2 text-sm text-slate-600">
        Press <strong>Analyse</strong> to check this report against its rules. Simple checks answer in about a second;
        the ones that need the report read are sent to the model and arrive in batches.
      </p>
    );
  }
  const label = {
    quick: "Running code checks…",
    judging: `LLM batches: ${state.batchesDone} of ${state.batchesTotal}`,
    saving: "Saving the run…",
    done: "Done",
    offline: "Checked in this browser",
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
          {state.cachedBatches > 0 &&
            ` · ${state.cachedBatches} batch${state.cachedBatches === 1 ? "" : "es"} from cache`}
          {state.run?.duplicate && " · same result as the last run"}
        </p>
      )}
      {state.phase === "offline" && <OfflineNote state={state} />}
      {state.fallback && (
        <p role="status" className="rounded bg-amber-50 px-2 py-1 text-amber-900">
          Answered by the fallback model, <span className="font-mono">{state.model}</span>. {state.fallback}
        </p>
      )}
    </div>
  );
}

function ChangesNote({
  before,
  after,
  models: [was, now],
  inBrowser,
}: {
  before: Finding[];
  after: Finding[];
  models: [string | null, string | null];
  inBrowser: boolean;
}) {
  const changes = compareFindings(before, after);
  const flaggedFirst = changes.firstCheck.filter((f) => f.status === "flagged");
  // a check in the browser leaves the model rules out: they're still live, just not run here
  const gone = inBrowser ? changes.gone.filter((f) => f.bucket !== "llm") : changes.gone;
  const notInBrowser = changes.gone.length - gone.length;
  const named = (list: Finding[]) => (list.length ? list.map((f) => `${f.rule_id} ${f.title}`).join("; ") : "none");
  return (
    <div data-testid="changes" className="mt-2 rounded bg-slate-50 px-2 py-1.5 text-xs text-slate-700">
      <p className="font-medium text-slate-900">Since the last check</p>
      <p>
        <span className="text-emerald-800">Fixed: {named(changes.fixed)}</span>
      </p>
      <p>
        <span className={changes.added.length ? "text-red-800" : undefined}>New: {named(changes.added)}</span>
      </p>
      {changes.uncheckable.length > 0 && <p>Couldn&apos;t check again: {named(changes.uncheckable)}</p>}
      {gone.length > 0 && <p>No longer checked: {named(gone)}</p>}
      {notInBrowser > 0 && (
        <p>
          Not checked in this browser: {notInBrowser} model rule{notInBrowser === 1 ? "" : "s"}
        </p>
      )}
      {changes.firstCheck.length > 0 && (
        <p>
          Checked this time, not last time: {changes.firstCheck.length}
          {flaggedFirst.length > 0 && `, flagged: ${named(flaggedFirst)}`}
        </p>
      )}
      {was && now && was !== now && (
        <p className="text-amber-900">
          Judged by a different model ({was}, then {now}), so some differences may be the model&apos;s.
        </p>
      )}
      <p className="text-slate-500">
        Still flagged: {changes.stillFlagged.length} · Unchanged: {changes.unchanged}
      </p>
    </div>
  );
}

function OfflineNote({ state }: { state: AnalysisState }) {
  const ran = state.findings.filter((f) => f.decided_by).length;
  return (
    <p data-testid="offline-note" role="status" className="rounded bg-amber-50 px-2 py-1 text-amber-900">
      The Pre-QA API couldn&apos;t be reached, so {ran} check{ran === 1 ? "" : "s"} ran in this browser: the code rules,
      and the text rules with the phrase matcher, as the rules were on{" "}
      {state.rulesFrom ? new Date(state.rulesFrom).toLocaleString() : "their last load"}. Nothing was saved, and the
      checks the model reads need the API, as does the release gate. Press <strong>Analyse again</strong> once it&apos;s
      back.
    </p>
  );
}

function Group({
  title,
  hint,
  count,
  label,
  tone,
  children,
}: {
  title: string;
  hint?: string;
  count: number;
  label?: string;
  tone: string;
  children: React.ReactNode;
}) {
  return (
    <section>
      <h3 className={`mb-2 text-sm font-semibold ${tone}`}>
        {title} <span className="font-normal text-slate-500">({label ?? count})</span>
      </h3>
      {hint && count > 0 && <p className="-mt-1 mb-2 text-xs text-slate-500">{hint}</p>}
      {count === 0 ? <p className="text-sm text-slate-400">None so far.</p> : <ul className="space-y-2">{children}</ul>}
    </section>
  );
}
