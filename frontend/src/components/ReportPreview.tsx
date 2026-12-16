"use client";

import { useEffect, useRef } from "react";
import { ReportFiles } from "@/components/ReportFiles";
import type { ReportDetail } from "@/lib/api";
import { humanize } from "@/lib/format";
import { highlight } from "@/lib/highlight";

export type Focus = { page: number | null; evidence: string; key: number };

export function ReportPreview({ detail, focus }: { detail: ReportDetail; focus: Focus | null }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!focus?.page) return;
    const target =
      container.current?.querySelector<HTMLElement>(`#page-${focus.page} mark`) ??
      container.current?.querySelector<HTMLElement>(`#page-${focus.page}`);
    target?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [focus]);

  const { report } = detail;
  const attachments = Object.entries(report.attachments).filter(([, text]) => text.trim());
  return (
    <div ref={container} className="space-y-4" aria-label="Report preview">
      {detail.pages.map((page) => {
        const focused = focus?.page === page.number;
        return (
          <article
            key={page.id}
            id={`page-${page.number}`}
            data-focused={focused || undefined}
            className="scroll-mt-20 rounded-md border border-slate-200 bg-white px-8 py-6 shadow-sm transition-shadow data-focused:ring-2 data-focused:ring-teal-500"
          >
            <header className="mb-3 flex items-baseline justify-between border-b border-slate-100 pb-2">
              <h3 className="font-semibold text-slate-900">{page.title}</h3>
              <span className="text-xs text-slate-400">Page {page.number}</span>
            </header>
            <p className="whitespace-pre-line text-sm leading-6 text-slate-700">
              {highlight(page.body, focused ? focus?.evidence : null).map((piece, i) =>
                piece.mark ? (
                  <mark key={i} className="rounded bg-amber-200 px-0.5 text-slate-900">
                    {piece.text}
                  </mark>
                ) : (
                  <span key={i}>{piece.text}</span>
                ),
              )}
            </p>
          </article>
        );
      })}
      <ReportFiles detail={detail} />
      <details className="rounded-md border border-slate-200 bg-white px-5 py-3 text-sm shadow-sm">
        <summary className="cursor-pointer font-medium text-slate-800">Report data and attachments</summary>
        <dl className="mt-3 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
          {Object.entries(report.fields).map(([key, value]) => (
            <div key={key} className="contents">
              <dt className="text-slate-500">{humanize(key)}</dt>
              <dd className="font-mono break-all text-slate-800">
                {typeof value === "object" ? JSON.stringify(value) : String(value)}
              </dd>
            </div>
          ))}
        </dl>
        {attachments.map(([name, text]) => (
          <div key={name} className="mt-4">
            <p className="text-xs font-medium text-slate-500">
              Attachment: {humanize(name)}
              {detail.files.some((f) => f.attachment === name && f.text && f.notes.length === 0) &&
                " (typed transcript; the checks read the text from the file above)"}
            </p>
            <pre className="mt-1 rounded bg-slate-50 p-3 text-xs whitespace-pre-wrap text-slate-700">{text}</pre>
          </div>
        ))}
      </details>
    </div>
  );
}
