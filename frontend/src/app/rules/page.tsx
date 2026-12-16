"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Badge, BUCKET_TONE } from "@/components/Badge";
import { Button } from "@/components/Button";
import { ErrorNote } from "@/components/Card";
import { RuleBody } from "@/components/RuleBody";
import { RuleEditor } from "@/components/RuleEditor";
import { api, type Rule, type RuleDraft } from "@/lib/api";
import { BUCKET_LABEL, humanize } from "@/lib/format";
import { emptyForm, formFromRule, type RuleForm } from "@/lib/rule-form";

type Editing = { title: string; form: RuleForm; id: string | null };

const ALL = "all";

export default function RulesPage() {
  const rules = useQuery({ queryKey: ["rules"], queryFn: api.rules });
  const info = useQuery({ queryKey: ["info"], queryFn: api.info });
  const reports = useQuery({ queryKey: ["reports"], queryFn: api.reports });
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<Editing | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const reportTypes = useMemo(
    () => [...new Set([...(info.data?.report_types ?? []), ...(reports.data?.map((r) => r.type) ?? [])])].sort(),
    [info.data, reports.data],
  );
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["rules"] }),
      queryClient.invalidateQueries({ queryKey: ["info"] }),
      queryClient.invalidateQueries({ queryKey: ["gate"] }),
    ]);
  const save = async (draft: RuleDraft) => {
    if (editing?.id) await api.updateRule(editing.id, draft);
    else await api.createRule(draft);
    await refresh();
  };
  const remove = async (rule: Rule) => {
    setActionError(null);
    try {
      await api.deleteRule(rule.id);
      await refresh();
    } catch (e) {
      setActionError(e);
    }
  };
  const [pack, setPack] = useState(ALL);
  const [bucket, setBucket] = useState(ALL);
  const packs = useMemo(() => [...new Set(rules.data?.map((r) => r.pack))], [rules.data]);
  const shown = rules.data?.filter((r) => (pack === ALL || r.pack === pack) && (bucket === ALL || r.bucket === bucket));
  const counts = (b: string) => rules.data?.filter((r) => r.bucket === b && !r.disabled).length ?? 0;

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <header>
        <div className="flex items-start justify-between gap-4">
          <h1 className="text-xl font-semibold">Rules</h1>
          <Button onClick={() => setEditing({ title: "New rule", form: emptyForm(reportTypes.slice(0, 1)), id: null })}>
            New rule
          </Button>
        </div>
        <p className="mt-1 text-sm text-slate-600">
          One Markdown file per check. The frontmatter decides whether a rule applies, and for code rules what flags it. The body
          is the check in plain words, which the LLM reads for judgement rules. {counts("code")} code, {counts("text")} code +
          classifier and {counts("llm")} LLM rules are switched on. Rules you add here are saved as the same kind of file and
          used on the next Analyse; the bundled ones are read-only, but you can copy one to a new rule.
        </p>
      </header>
      <div className="flex flex-wrap gap-3 text-sm">
        <label className="flex items-center gap-2">
          Pack
          <select value={pack} onChange={(e) => setPack(e.target.value)} className="rounded border border-slate-300 bg-white px-2 py-1">
            <option value={ALL}>All packs</option>
            {packs.map((p) => (
              <option key={p} value={p}>
                {humanize(p.replaceAll("-", "_"))}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          Decided by
          <select value={bucket} onChange={(e) => setBucket(e.target.value)} className="rounded border border-slate-300 bg-white px-2 py-1">
            <option value={ALL}>Anything</option>
            {Object.entries(BUCKET_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {rules.error && <ErrorNote error={rules.error} />}
      {actionError !== null && <ErrorNote error={actionError} />}
      <ul className="space-y-2">
        {shown?.map((rule) => (
          <RuleRow
            key={rule.id}
            rule={rule}
            onEdit={() => setEditing({ title: `Edit ${rule.id}`, form: formFromRule(rule, rule.offline), id: rule.id })}
            onCopy={() => setEditing({ title: `New rule from ${rule.id}`, form: formFromRule(rule, rule.offline, true), id: null })}
            onDelete={() => remove(rule)}
          />
        ))}
      </ul>
      {editing && (
        <RuleEditor
          title={editing.title}
          initial={editing.form}
          editingId={editing.id}
          reportTypes={reportTypes}
          packs={packs}
          reports={reports.data ?? []}
          onSave={save}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

type RowProps = { rule: Rule; onEdit: () => void; onCopy: () => void; onDelete: () => void };

function RuleRow({ rule, onEdit, onCopy, onDelete }: RowProps) {
  return (
    <li className="rounded-md border border-slate-200 bg-white shadow-xs" data-testid={`rule-${rule.id}`}>
      <details>
        <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-4 py-3 text-sm">
          <span className="font-mono text-xs text-slate-500">{rule.id}</span>
          <span className="flex-1 font-medium text-slate-900">{rule.title}</span>
          <Badge tone={rule.severity === "critical" ? "red" : "amber"}>{rule.severity}</Badge>
          <Badge tone={BUCKET_TONE[rule.bucket]}>{BUCKET_LABEL[rule.bucket]}</Badge>
          {rule.source === "custom" && <Badge tone="teal">yours</Badge>}
          {rule.compiled_from && (rule.stale ? <Badge tone="amber">text changed since compiled</Badge> : <Badge>compiled from its text</Badge>)}
          {rule.disabled && <Badge>switched off</Badge>}
        </summary>
        <div className="space-y-3 border-t border-slate-100 px-4 py-3 text-sm">
          <p className="text-slate-600">
            Card text when flagged: <span className="text-slate-900">{rule.wording}</span>
          </p>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
            <dt className="text-slate-500">Report types</dt>
            <dd>{rule.applies_to.map(humanize).join(", ")}</dd>
            {rule.tags && (
              <>
                <dt className="text-slate-500">Only with tags</dt>
                <dd>{rule.tags.join(", ")}</dd>
              </>
            )}
            {rule.requires.length > 0 && (
              <>
                <dt className="text-slate-500">Needs</dt>
                <dd>{rule.requires.map(humanize).join(", ")}</dd>
              </>
            )}
            {rule.value_check && (
              <>
                <dt className="text-slate-500">Value check</dt>
                <dd>
                  The LLM reads “{rule.value_check.label}”; code compares it with{" "}
                  <code className="font-mono">{rule.value_check.path}</code> (±{rule.value_check.tolerance})
                </dd>
              </>
            )}
            <dt className="text-slate-500">File</dt>
            <dd className="font-mono">
              {rule.pack}/{rule.file}
            </dd>
          </dl>
          <RuleBody body={rule.body} />
          {rule.when !== null && rule.when !== undefined && (
            <pre className="overflow-x-auto rounded bg-slate-50 p-3 text-xs text-slate-700">{JSON.stringify(rule.when, null, 2)}</pre>
          )}
          <details className="text-xs">
            <summary className="cursor-pointer text-slate-500">Rule file</summary>
            <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-3 text-slate-700">{rule.markdown}</pre>
          </details>
          <div className="flex gap-2">
            {rule.source === "custom" ? (
              <>
                <Button variant="secondary" onClick={onEdit}>
                  Edit
                </Button>
                <Button variant="ghost" onClick={onDelete}>
                  Delete
                </Button>
              </>
            ) : (
              <Button variant="secondary" onClick={onCopy}>
                Copy to a new rule
              </Button>
            )}
          </div>
        </div>
      </details>
    </li>
  );
}
