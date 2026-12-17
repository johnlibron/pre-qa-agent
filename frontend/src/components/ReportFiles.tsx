"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type DragEvent, type FormEvent, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/Badge";
import { Button } from "@/components/Button";
import { type Api, ApiError, type FileInfo, type ReportDetail, type Rule, api as defaultApi } from "@/lib/api";
import { fileSize, humanize, READ_BY } from "@/lib/format";

type Props = { detail: ReportDetail; client?: Api };

/** What a report's checks look for: each attachment a rule needs, with the rules that need it. */
export function neededInputs(rules: Rule[], detail: ReportDetail): { name: string; rules: string[] }[] {
  const { type, client, tags } = detail.report;
  const needs = new Map<string, string[]>();
  for (const rule of rules) {
    // the same test as the API's Rule.applies, so the list matches what Analyse runs
    if (rule.disabled || !rule.applies_to.includes(type)) continue;
    if (rule.clients && !(client && rule.clients.includes(client))) continue;
    if (rule.tags && !rule.tags.some((t) => tags.includes(t))) continue;
    for (const name of rule.requires) needs.set(name, [...(needs.get(name) ?? []), rule.id]);
  }
  return [...needs].map(([name, ids]) => ({ name, rules: ids })).sort((a, b) => a.name.localeCompare(b.name));
}

export function ReportFiles({ detail, client = defaultApi }: Props) {
  const reportId = detail.report.id;
  const inspection =
    typeof detail.report.fields.inspection_date === "string" ? detail.report.fields.inspection_date : null;
  const photos = detail.files.filter((f) => f.kind === "photo");
  const documents = detail.files.filter((f) => f.kind === "document");
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => client.rules(), enabled: Boolean(client.rules) });
  const needed = neededInputs(rules.data ?? [], detail);
  const [preset, setPreset] = useState<{ name: string; key: number } | null>(null);
  return (
    <section
      aria-label="Attachments and photos"
      className="rounded-md border border-slate-200 bg-white px-5 py-4 shadow-sm"
    >
      <h3 className="font-semibold text-slate-900">Attachments and photos</h3>
      <p className="mt-1 text-sm text-slate-600">
        Some checks read a document (such as a title search) or the site photos. Add them here, then press{" "}
        <strong>Analyse</strong> again to run those checks.
      </p>

      {needed.length > 0 && (
        <div className="mt-3" data-testid="needed-inputs">
          <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">What the checks look for</p>
          <ul className="mt-1 divide-y divide-slate-100 rounded border border-slate-200">
            {needed.map((need) => {
              const have = detail.inputs.includes(need.name);
              // uploaded, but nothing read from it (a photo without a date stamp, a scan OCR couldn't read)
              const unread =
                !have &&
                detail.files.some((f) =>
                  need.name === "photos" ? f.kind === "photo" : f.kind === "document" && f.attachment === need.name,
                );
              return (
                <li key={need.name} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                  <span className={have ? "text-emerald-700" : "text-amber-700"} aria-hidden>
                    {have ? "✓" : "!"}
                  </span>
                  <span className="font-medium text-slate-800">{humanize(need.name)}</span>
                  <Badge tone={have ? "teal" : "amber"}>
                    {have ? "added" : unread ? "added, but couldn't be read" : "missing"}
                  </Badge>
                  <span className="text-xs text-slate-500">
                    needed by <span className="font-mono">{need.rules.join(", ")}</span>
                  </span>
                  {!have && !unread && (
                    <button
                      type="button"
                      onClick={() => setPreset({ name: need.name, key: Date.now() })}
                      className="ml-auto text-xs font-medium text-teal-700 underline hover:text-teal-900"
                    >
                      Add {need.name === "photos" ? "photos" : "it"}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {documents.length > 0 && (
        <ul className="mt-4 space-y-3">
          {documents.map((file) => (
            <DocumentRow key={file.id} file={file} reportId={reportId} client={client} />
          ))}
        </ul>
      )}

      {photos.length > 0 && (
        <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
          {photos.map((file) => (
            <PhotoTile key={file.id} file={file} reportId={reportId} inspection={inspection} client={client} />
          ))}
        </ul>
      )}

      {detail.files.length === 0 && <p className="mt-3 text-sm text-slate-500">No files added to this report yet.</p>}
      <UploadForm
        key={`${reportId}:${preset?.key ?? 0}:${rules.isSuccess}`} // a fresh form per report, and once the rules load
        reportId={reportId}
        client={client}
        names={needed.map((n) => n.name).filter((n) => n !== "photos")}
        initial={preset?.name ?? needed.find((n) => n.name !== "photos" && !detail.inputs.includes(n.name))?.name}
        focus={Boolean(preset)}
      />
    </section>
  );
}

function ReadBadge({ file }: { file: FileInfo }) {
  const label = READ_BY[file.method] ?? file.method;
  return (
    <Badge tone={file.method === "none" ? "amber" : file.method.includes("ocr") ? "teal" : "slate"}>{label}</Badge>
  );
}

function DocumentRow({ file, reportId, client }: { file: FileInfo; reportId: string; client: Api }) {
  const url = client.fileUrl(reportId, file.id);
  return (
    <li className="rounded border border-slate-200 p-3" data-testid="document-file">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium text-slate-800">{humanize(file.attachment ?? "document")}</span>
        <a href={url} target="_blank" rel="noreferrer" className="text-teal-700 underline hover:text-teal-900">
          {file.filename}
        </a>
        <span className="text-xs text-slate-400">
          {fileSize(file.size)}
          {file.pages > 1 && ` · ${file.pages} pages`}
          {file.ocr_pages > 0 && ` · ${file.ocr_pages} by OCR`}
        </span>
        <ReadBadge file={file} />
        {file.source === "uploaded" && <DeleteButton file={file} reportId={reportId} client={client} />}
      </div>
      {file.notes.map((note) => (
        <p key={note} className="mt-1 text-xs text-amber-800">
          {note}
        </p>
      ))}
      {file.text && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs text-slate-600">Text read from the file</summary>
          <pre className="mt-1 max-h-64 overflow-auto rounded bg-slate-50 p-3 text-xs whitespace-pre-wrap text-slate-700">
            {file.text}
          </pre>
        </details>
      )}
    </li>
  );
}

function PhotoTile({
  file,
  reportId,
  inspection,
  client,
}: {
  file: FileInfo;
  reportId: string;
  inspection: string | null;
  client: Api;
}) {
  const url = client.fileUrl(reportId, file.id);
  const mismatch = Boolean(inspection && file.date_stamp && file.date_stamp !== inspection);
  return (
    <li className="overflow-hidden rounded border border-slate-200" data-testid="photo-file">
      <a href={url} target="_blank" rel="noreferrer">
        {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, not Next */}
        <img src={url} alt={file.caption || file.filename} className="aspect-4/3 w-full bg-slate-100 object-cover" />
      </a>
      <div className="space-y-1 p-2 text-xs">
        <p className="font-medium text-slate-800">{file.caption || file.filename}</p>
        <p className={mismatch ? "font-medium text-red-700" : "text-slate-600"}>
          Date stamp: {file.date_stamp ?? "not read"}
          {mismatch && ` (inspection ${inspection})`}
        </p>
        {file.stamp_text && <p className="font-mono text-[11px] break-all text-slate-400">OCR: {file.stamp_text}</p>}
        {file.notes.map((note) => (
          <p key={note} className="text-amber-800">
            {note}
          </p>
        ))}
        {file.source === "uploaded" && <DeleteButton file={file} reportId={reportId} client={client} />}
      </div>
    </li>
  );
}

function DeleteButton({ file, reportId, client }: { file: FileInfo; reportId: string; client: Api }) {
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () => client.deleteFile(reportId, file.id),
    onSuccess: () =>
      queryClient
        .invalidateQueries({ queryKey: ["report", reportId] })
        .then(() => queryClient.invalidateQueries({ queryKey: ["gate"] })),
  });
  return (
    <button
      type="button"
      onClick={() => remove.mutate()}
      disabled={remove.isPending}
      className="text-xs text-red-700 underline hover:text-red-900 disabled:text-slate-400"
      aria-label={`Remove ${file.filename}`}
    >
      Remove
    </button>
  );
}

const DOCUMENT_ACCEPT = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.webp,.txt";
const PHOTO_ACCEPT = ".png,.jpg,.jpeg,.tif,.tiff,.webp";
const OTHER = "__other";
const PHOTO = "__photo";

type UploadProps = { reportId: string; client: Api; names: string[]; initial?: string; focus: boolean };

/** Two steps: say what the file is (a document a check needs, a site photo, or another document), then pick it. */
function UploadForm({ reportId, client, names, initial, focus }: UploadProps) {
  const queryClient = useQueryClient();
  const [what, setWhat] = useState(initial === "photos" ? PHOTO : (initial ?? (names[0] || OTHER)));
  const [file, setFile] = useState<File | null>(null);
  const [other, setOther] = useState("");
  const [caption, setCaption] = useState("");
  const [inputKey, setInputKey] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [manyDropped, setManyDropped] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!focus) return;
    picker.current?.closest("form")?.scrollIntoView?.({ behavior: "smooth", block: "center" });
    picker.current?.focus({ preventScroll: true });
  }, [focus]);
  const kind = what === PHOTO ? "photo" : "document";
  const attachment = what === OTHER ? other : what === PHOTO ? "" : what;
  const upload = useMutation({
    mutationFn: () => client.uploadFile(reportId, { file: file!, kind, attachment, caption }),
    onSuccess: async () => {
      setFile(null);
      setCaption("");
      setInputKey((k) => k + 1);
      await queryClient
        .invalidateQueries({ queryKey: ["report", reportId] })
        .then(() => queryClient.invalidateQueries({ queryKey: ["gate"] }));
    },
  });
  const notImage = kind === "photo" && file !== null && !/\.(png|jpe?g|tiff?|webp)$/i.test(file.name);
  const missing = !file
    ? "Choose a file first."
    : notImage
      ? "A site photo must be an image (JPG, PNG, TIFF or WebP)."
      : kind === "document" && !attachment
        ? "Name the document first."
        : null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!missing) upload.mutate();
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files;
    if (dropped?.length) setFile(dropped[0]);
    setManyDropped((dropped?.length ?? 0) > 1);
  };
  return (
    <form onSubmit={submit} className="mt-4 space-y-3 border-t border-slate-100 pt-3 text-sm" aria-label="Add a file">
      <p className="font-medium text-slate-800">Add a file</p>
      <label className="flex flex-col gap-1 text-xs font-medium text-slate-700">
        1. What is it?
        <select
          aria-label="What is it?"
          value={what}
          onChange={(e) => setWhat(e.target.value)}
          className="w-72 rounded border border-slate-300 bg-white px-2 py-1.5 text-sm font-normal text-slate-900"
        >
          {names.map((name) => (
            <option key={name} value={name}>
              {humanize(name)}
            </option>
          ))}
          <option value={PHOTO}>Site photo</option>
          <option value={OTHER}>Another document…</option>
        </select>
      </label>
      {what === OTHER && (
        <label className="flex flex-col gap-1 text-xs text-slate-600">
          Its name, as a rule asks for it
          <input
            aria-label="Attachment name"
            placeholder="e.g. building_permit"
            value={other}
            onChange={(e) => setOther(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_"))}
            className="w-72 rounded border border-slate-300 px-2 py-1 font-mono text-xs text-slate-900"
          />
        </label>
      )}
      {what === PHOTO && (
        <label className="flex flex-col gap-1 text-xs text-slate-600">
          Caption (optional)
          <input
            aria-label="Caption"
            placeholder="e.g. Kitchen"
            value={caption}
            onChange={(e) => setCaption(e.target.value)}
            className="w-72 rounded border border-slate-300 px-2 py-1 text-xs text-slate-900"
          />
        </label>
      )}
      <div>
        <p className="mb-1 text-xs font-medium text-slate-700">2. Choose the file</p>
        <label
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={drop}
          className={`flex cursor-pointer flex-col items-center gap-1 rounded-md border-2 border-dashed px-4 py-5 text-center has-[input:focus-visible]:ring-2 has-[input:focus-visible]:ring-teal-500 ${
            dragging ? "border-teal-500 bg-teal-50" : "border-slate-300 hover:border-teal-400 hover:bg-slate-50"
          }`}
        >
          <input
            key={inputKey}
            ref={picker}
            type="file"
            aria-label="Choose a file"
            accept={kind === "photo" ? PHOTO_ACCEPT : DOCUMENT_ACCEPT}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="sr-only"
          />
          {file ? (
            <>
              <span className="font-medium text-slate-800" data-testid="chosen-file">
                {file.name}
              </span>
              <span className="text-xs text-slate-500">{fileSize(file.size)} · click to choose a different file</span>
            </>
          ) : (
            <>
              <span className="font-medium text-teal-700">Click to choose a file, or drop it here</span>
              <span className="text-xs text-slate-500">
                {kind === "photo"
                  ? "A photo: JPG, PNG, TIFF or WebP. Its date stamp is read."
                  : "PDF, a scan or photo of the page (JPG, PNG, TIFF, WebP) or a text file. Scans are read by OCR."}
              </span>
            </>
          )}
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="secondary" loading={upload.isPending} disabled={Boolean(missing)}>
          Upload and read
        </Button>
        {missing && <span className="text-xs text-slate-500">{missing}</span>}
        {manyDropped && <span className="text-xs text-amber-800">One file at a time: only the first was kept.</span>}
      </div>
      {upload.error && (
        <p role="alert" className="text-xs text-red-700">
          {upload.error instanceof ApiError ? upload.error.message : "Upload failed."}
        </p>
      )}
    </form>
  );
}
