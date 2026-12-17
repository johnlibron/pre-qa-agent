"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Badge, BUCKET_TONE } from "@/components/Badge";
import { Button } from "@/components/Button";
import { ErrorNote } from "@/components/Card";
import { RuleBody } from "@/components/RuleBody";
import { RuleEditor } from "@/components/RuleEditor";
import { RuleReleases } from "@/components/RuleReleases";
import { api, type Info, type Rule, type RuleDraft } from "@/lib/api";
import { savedReviewer, saveReviewer } from "@/lib/gate";
import { BUCKET_LABEL, humanize } from "@/lib/format";
import { emptyForm, formFromRule, type RuleForm } from "@/lib/rule-form";

type Editing = { title: string; form: RuleForm; id: string | null };

const ALL = "all";

export default function RulesPage() {
  const rules = useQuery({ queryKey: ["rules", "draft"], queryFn: api.draftRules });
  const releases = useQuery({ queryKey: ["rules", "releases"], queryFn: api.ruleReleases });
  const [reviewer, setReviewer] = useState(savedReviewer);
  const onReviewer = (name: string) => {
    setReviewer(name);
    saveReviewer(name);
  };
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
  const [search, setSearch] = useState("");
  const packs = useMemo(() => [...new Set(rules.data?.map((r) => r.pack))], [rules.data]);
  const words = search.trim().toLowerCase();
  const shown = rules.data?.filter(
    (r) =>
      (pack === ALL || r.pack === pack) &&
      (bucket === ALL || r.bucket === bucket) &&
      (!words || `${r.id} ${r.title} ${r.wording}`.toLowerCase().includes(words)),
  );
  const counts = (b: string) => rules.data?.filter((r) => r.bucket === b && !r.disabled && r.release !== "deleted").length ?? 0;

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
          Every check a report goes through, written in plain words. Click a rule to see what it checks and how. New rules
          and changes are saved as drafts: Analyse only uses them after you publish a release below. The built-in rules
          can&apos;t be edited, but you can copy one to start a new rule.
        </p>
        <ul className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-3" aria-label="Who decides a rule">
          <li className="rounded border border-slate-200 bg-white p-2">
            <Badge tone={BUCKET_TONE.code}>{BUCKET_LABEL.code}</Badge> {counts("code")} on. Decided instantly by a fixed
            check on the report&apos;s fields, such as a total or a date.
          </li>
          <li className="rounded border border-slate-200 bg-white p-2">
            <Badge tone={BUCKET_TONE.text}>{BUCKET_LABEL.text}</Badge> {counts("text")} on. The same, plus a yes/no
            question about the text, answered by a small model on this machine.
          </li>
          <li className="rounded border border-slate-200 bg-white p-2" data-testid="llm-legend">
            <Badge tone={BUCKET_TONE.llm}>{BUCKET_LABEL.llm}</Badge> {counts("llm")} on. When you press Analyse,
            read like a reviewer would by {judgeName(info.data)}.
          </li>
        </ul>
      </header>
      {releases.data && (
        <RuleReleases
          live={releases.data.live}
          pending={releases.data.pending}
          releases={releases.data.releases}
          reviewer={reviewer}
          onReviewer={onReviewer}
          onCheck={api.checkRelease}
          onPublish={async (note) => {
            const result = await api.publishRelease(reviewer.trim(), note);
            await refresh();
            return result;
          }}
          onRollBack={async (id) => {
            await api.rollBack(id, reviewer.trim());
            await refresh();
          }}
          onDiscard={async () => {
            await api.discardDrafts();
            await refresh();
          }}
        />
      )}
      {releases.error && <ErrorNote error={releases.error} />}
      <div className="flex flex-wrap gap-3 text-sm">
        <input
          type="search"
          aria-label="Search rules"
          placeholder="Search by id or words, e.g. receipt"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-64 rounded border border-slate-300 bg-white px-2 py-1"
        />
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
      {shown?.length === 0 && <p className="text-sm text-slate-500">No rule matches.</p>}
      <ul className="space-y-2">
        {shown?.map((rule) => (
          <RuleRow
            key={rule.id}
            rule={rule}
            judge={judgeName(info.data)}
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

/** "the model gemini:… (falling back to ollama:…)", or the offline stand-in when no model is set. */
function judgeName(info: Info | undefined) {
  if (!info) return "the model";
  if (info.offline) return "the offline stand-in (no model is set up)";
  return `the model ${info.model}${info.fallback_model ? ` (or ${info.fallback_model} if it can't be reached)` : ""}`;
}

type RowProps = { rule: Rule; judge: string; onEdit: () => void; onCopy: () => void; onDelete: () => void };

function RuleRow({ rule, judge, onEdit, onCopy, onDelete }: RowProps) {
  return (
    <li className="rounded-md border border-slate-200 bg-white shadow-xs" data-testid={`rule-${rule.id}`}>
      <details>
        <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-4 py-3 text-sm">
          <span className="font-mono text-xs text-slate-500">{rule.id}</span>
          <span className="flex-1 font-medium text-slate-900">{rule.title}</span>
          <Badge tone={rule.severity === "critical" ? "red" : "amber"}>{rule.severity}</Badge>
          <Badge tone={BUCKET_TONE[rule.bucket]}>{BUCKET_LABEL[rule.bucket]}</Badge>
          {rule.source === "custom" && <Badge tone="teal">yours</Badge>}
          {rule.release !== "live" && <Badge tone={rule.release === "deleted" ? "red" : "amber"}>{`${rule.release}, not released`}</Badge>}
          {rule.compiled_from && (rule.stale ? <Badge tone="amber">text changed since compiled</Badge> : <Badge>compiled from its text</Badge>)}
          {rule.disabled && <Badge>switched off</Badge>}
        </summary>
        <div className="space-y-3 border-t border-slate-100 px-4 py-3 text-sm">
          <p className="text-slate-600">
            Card text when flagged: <span className="text-slate-900">{rule.wording}</span>
          </p>
          {rule.bucket === "llm" && (
            <p className="rounded bg-violet-50 px-2 py-1 text-xs text-violet-900" data-testid="llm-reader">
              When you press Analyse, this rule is read by {judge}. It gets the text below with the report and answers
              flag or pass, with a reason and a quote.
              {rule.has_offline && " The rule file's offline section is only a rough stand-in for when no model is set up."}
            </p>
          )}
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
            <dt className="text-slate-500">Report types</dt>
            <dd>{rule.applies_to.map(humanize).join(", ")}</dd>
            {rule.clients && (
              <>
                <dt className="text-slate-500">Only for clients</dt>
                <dd className="font-mono">{rule.clients.join(", ")}</dd>
              </>
            )}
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
            {rule.release === "deleted" ? (
              <span className="text-xs text-slate-500">Deleted in the working copy; still live until the next release.</span>
            ) : rule.source === "custom" ? (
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
