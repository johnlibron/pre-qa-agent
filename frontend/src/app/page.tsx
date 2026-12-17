"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge } from "@/components/Badge";
import { Button } from "@/components/Button";
import { ErrorNote } from "@/components/Card";
import { PreQaPanel } from "@/components/PreQaPanel";
import { ReportEditor } from "@/components/ReportEditor";
import { type Focus, ReportPreview } from "@/components/ReportPreview";
import { api, type Finding, type Report } from "@/lib/api";
import { humanize } from "@/lib/format";

export default function ReviewPage() {
  const queryClient = useQueryClient();
  const reports = useQuery({ queryKey: ["reports"], queryFn: api.reports });
  const [chosen, setChosen] = useState<string | null>(null);
  const selectedId = chosen ?? reports.data?.[0]?.id ?? null;
  const detail = useQuery({
    queryKey: ["report", selectedId],
    queryFn: () => api.report(selectedId!),
    enabled: Boolean(selectedId),
  });
  const [focus, setFocus] = useState<Focus | null>(null);
  const [editing, setEditing] = useState<"edit" | "new" | null>(null);

  const select = (id: string) => {
    setChosen(id);
    setFocus(null);
  };
  const onSelectFinding = (finding: Finding) =>
    setFocus({ page: finding.page, evidence: finding.evidence, key: Date.now() });

  async function save(report: Report) {
    const saved = await api.saveReport(report);
    await queryClient.invalidateQueries({ queryKey: ["reports"] });
    await queryClient.invalidateQueries({ queryKey: ["gate"] });
    await queryClient.invalidateQueries({ queryKey: ["validation"] });
    queryClient.setQueryData(["report", saved.report.id], saved);
    select(saved.report.id);
  }

  async function reset(id: string) {
    await api.resetReport(id);
    await queryClient.invalidateQueries({ queryKey: ["reports"] });
    await queryClient.invalidateQueries({ queryKey: ["report", id] });
    await queryClient.invalidateQueries({ queryKey: ["gate"] });
    await queryClient.invalidateQueries({ queryKey: ["validation"] });
    if (detail.data?.source === "uploaded") setChosen(null);
  }

  if (reports.error) return <ErrorNote error={reports.error} />;

  return (
    <div className="grid gap-6 lg:grid-cols-[230px_minmax(0,1fr)_400px]">
      <nav aria-label="Reports" className="space-y-2">
        <h2 className="text-sm font-semibold text-slate-700">Reports</h2>
        <ul className="space-y-1">
          {reports.data?.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => select(r.id)}
                aria-current={r.id === selectedId ? "true" : undefined}
                className="w-full rounded-md px-3 py-2 text-left text-sm hover:bg-white aria-[current=true]:bg-white aria-[current=true]:shadow-sm aria-[current=true]:ring-1 aria-[current=true]:ring-slate-200"
              >
                <span className="block font-medium text-slate-900">{r.title}</span>
                <span className="flex items-center gap-1 text-xs text-slate-500">
                  {humanize(r.type)} {r.source !== "sample" && <Badge tone="teal">{r.source}</Badge>}
                </span>
              </button>
            </li>
          ))}
        </ul>
        <Button variant="secondary" className="w-full" disabled={!detail.data} onClick={() => setEditing("new")}>
          New report from this one
        </Button>
      </nav>

      <section aria-label="Report" className="min-w-0">
        {detail.error && <ErrorNote error={detail.error} />}
        {detail.data && (
          <>
            <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
              <div>
                <h1 className="text-xl font-semibold">{detail.data.report.title}</h1>
                <p className="mt-1 flex flex-wrap items-center gap-1.5 text-sm text-slate-500">
                  <span className="font-mono">{detail.data.report.id}</span>· {humanize(detail.data.report.type)}
                  {detail.data.report.client && (
                    <span data-testid="report-client">
                      · for <span className="font-mono text-slate-700">{detail.data.report.client}</span>
                    </span>
                  )}
                  {detail.data.report.tags.map((t) => (
                    <Badge key={t}>{t}</Badge>
                  ))}
                </p>
                {detail.data.report.note && <p className="mt-2 max-w-2xl text-sm text-slate-600">{detail.data.report.note}</p>}
              </div>
              <Button variant="secondary" onClick={() => setEditing("edit")}>
                Edit report
              </Button>
            </div>
            <ReportPreview detail={detail.data} focus={focus} />
          </>
        )}
      </section>

      <div className="lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto lg:pr-1">
        {selectedId && (
          <PreQaPanel
            key={selectedId}
            reportId={selectedId}
            onSelect={onSelectFinding}
            onEditReport={() => setEditing("edit")}
          />
        )}
      </div>

      {editing && detail.data && (
        <ReportEditor
          title={editing === "new" ? "New report" : `Edit ${detail.data.report.id}`}
          initial={
            editing === "new"
              ? { ...detail.data.report, id: `${detail.data.report.id}-copy`, title: `${detail.data.report.title} (copy)` }
              : detail.data.report
          }
          canReset={editing === "edit" && detail.data.source !== "sample"}
          onSave={save}
          onReset={() => reset(detail.data!.report.id)}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}
