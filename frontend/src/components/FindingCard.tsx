"use client";

import type { Finding, Mark } from "@/lib/api";
import { BUCKET_LABEL, classifierLabel, DECIDED_BY, isOffline } from "@/lib/format";
import { Badge, BUCKET_TONE } from "./Badge";
import { OverrideControl, type OverrideProps } from "./OverrideControl";

const MARKS: { mark: Mark; label: string; hint: string }[] = [
  { mark: "useful", label: "Useful", hint: "Right, and worth flagging" },
  { mark: "fixed", label: "Fixed it", hint: "Right, and I've fixed the report" },
  { mark: "wrong", label: "Wrong", hint: "Not a real problem: a false alarm" },
];

type Props = {
  finding: Finding;
  onSelect?: (finding: Finding) => void;
  mark?: Mark;
  onMark?: (finding: Finding, mark: Mark) => void;
  /** Set when this finding blocks the release of a saved run. */
  override?: OverrideProps;
  /** Open a fix for this finding: its page's text, or the report's data. */
  onFix?: (finding: Finding) => void;
};

export function FindingCard({ finding, onSelect, mark, onMark, override, onFix }: Props) {
  const overridden = Boolean(override?.current);
  const tone = overridden
    ? "border-l-slate-300 bg-slate-50"
    : finding.status !== "flagged"
      ? "border-slate-200"
      : finding.severity === "critical"
        ? "border-l-red-600"
        : "border-l-amber-500";
  const clickable = Boolean(onSelect && finding.page);
  return (
    <li
      className={`rounded-md border border-slate-200 border-l-4 p-3 text-sm shadow-xs ${overridden ? "" : "bg-white"} ${tone}`}
      data-testid={`finding-${finding.rule_id}`}
      data-status={finding.status}
      data-overridden={overridden || undefined}
    >
      <button
        type="button"
        disabled={!clickable}
        onClick={() => onSelect?.(finding)}
        className="block w-full text-left enabled:cursor-pointer"
        aria-label={clickable ? `${finding.message} Show on page ${finding.page}` : undefined}
      >
        <div className="mb-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
          <span className="font-mono">{finding.rule_id}</span>
          {finding.page && <span>· p.{finding.page}</span>}
          {isOffline(finding.decided_by) ? (
            <Badge tone="slate">LLM rule · offline</Badge>
          ) : (
            <Badge tone={BUCKET_TONE[finding.bucket]}>{BUCKET_LABEL[finding.bucket]}</Badge>
          )}
          {finding.status === "not_run" && (
            <Badge tone={finding.severity === "critical" ? "red" : "amber"}>{finding.severity}</Badge>
          )}
          {overridden && <Badge tone="amber">Overridden</Badge>}
        </div>
        <p className={`font-medium ${overridden ? "text-slate-500" : "text-slate-900"}`}>{finding.message}</p>
        {finding.reason && finding.reason !== finding.message && (
          <p className="mt-1 text-slate-600">{finding.reason}</p>
        )}
        {finding.evidence && finding.status === "flagged" && (
          <blockquote className="mt-2 border-l-2 border-slate-300 pl-2 text-xs text-slate-600 italic">
            “{finding.evidence}”
          </blockquote>
        )}
      </button>
      {(finding.values.length > 0 || finding.classifier.length > 0 || finding.decided_by) && (
        <details className="mt-2 text-xs text-slate-500">
          <summary className="cursor-pointer">How it was decided</summary>
          <ul className="mt-1 space-y-0.5">
            {finding.decided_by && <li>Decided by: {DECIDED_BY[finding.decided_by]}</li>}
            {finding.values.map((v) => (
              <li key={v.label}>
                Read from the report: {v.label} = <span className="font-mono">{v.value}</span>
              </li>
            ))}
            {finding.classifier.map((a, i) => (
              <li key={i}>
                {`Classifier (${classifierLabel(a.engine)}): “${a.question}” → ${a.probability >= 0.5 ? "yes" : "no"} (${Math.round(a.probability * 100)}%)`}
                {a.matched.length > 0 && `, matched ${a.matched.join(", ")}`}
                {a.passage && (
                  <blockquote
                    className="mt-0.5 border-l-2 border-slate-300 pl-2 break-words italic"
                    data-testid="classifier-passage"
                  >
                    “{a.passage}”
                  </blockquote>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
      {onMark && finding.status !== "passed" && (
        <div className="mt-2 flex flex-wrap items-center gap-1" role="group" aria-label={`Mark ${finding.rule_id}`}>
          <span className="mr-1 text-xs text-slate-500">Was this right?</span>
          {MARKS.map((m) => (
            <button
              key={m.mark}
              type="button"
              title={`${m.hint}. Your marks help tune the rules; they don't change the release.`}
              aria-pressed={mark === m.mark}
              onClick={() => onMark(finding, m.mark)}
              className="rounded border border-slate-200 px-2 py-0.5 text-xs text-slate-600 hover:bg-slate-50 aria-pressed:border-teal-600 aria-pressed:bg-teal-50 aria-pressed:text-teal-800"
            >
              {m.label}
            </button>
          ))}
        </div>
      )}
      {finding.status === "not_run" && finding.severity === "warning" && (
        <p className="mt-2 text-xs text-slate-500">
          A warning: it doesn&apos;t hold the release, so it needs no override.
        </p>
      )}
      {onFix && finding.status === "flagged" && !overridden && (
        <button
          type="button"
          onClick={() => onFix(finding)}
          className="mt-2 mr-2 rounded border border-teal-600 px-2 py-0.5 text-xs font-medium text-teal-800 hover:bg-teal-50"
        >
          Fix this
        </button>
      )}
      {override && <OverrideControl ruleId={finding.rule_id} {...override} />}
    </li>
  );
}
