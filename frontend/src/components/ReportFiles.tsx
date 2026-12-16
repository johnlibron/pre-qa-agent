"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Badge } from "@/components/Badge";
import { Button } from "@/components/Button";
import { type Api, ApiError, type FileInfo, type ReportDetail, api as defaultApi } from "@/lib/api";
import { fileSize, humanize, READ_BY } from "@/lib/format";

type Props = { detail: ReportDetail; client?: Api };

export function ReportFiles({ detail, client = defaultApi }: Props) {
  const reportId = detail.report.id;
  const inspection =
    typeof detail.report.fields.inspection_date === "string" ? detail.report.fields.inspection_date : null;
  const photos = detail.files.filter((f) => f.kind === "photo");
  const documents = detail.files.filter((f) => f.kind === "document");
  return (
    <section
      aria-label="Attachments and photos"
      className="rounded-md border border-slate-200 bg-white px-5 py-4 shadow-sm"
    >
      <h3 className="font-semibold text-slate-900">Attachments and photos</h3>
      <p className="mt-1 text-xs text-slate-500">
        Scans and photos are read with Tesseract OCR; a PDF&apos;s text layer is used where it has one. The text read
        from a document becomes that attachment&apos;s text for the checks and the model.
      </p>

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

      {detail.files.length === 0 && <p className="mt-3 text-sm text-slate-500">No files yet.</p>}
      <UploadForm reportId={reportId} client={client} />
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

function UploadForm({ reportId, client }: { reportId: string; client: Api }) {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<"document" | "photo">("document");
  const [file, setFile] = useState<File | null>(null);
  const [attachment, setAttachment] = useState("");
  const [caption, setCaption] = useState("");
  const [inputKey, setInputKey] = useState(0);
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
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (file) upload.mutate();
  };
  return (
    <form onSubmit={submit} className="mt-4 space-y-2 border-t border-slate-100 pt-3 text-sm" aria-label="Add a file">
      <p className="font-medium text-slate-800">Add a file</p>
      <div className="flex flex-wrap items-center gap-4 text-xs">
        {(["document", "photo"] as const).map((value) => (
          <label key={value} className="flex items-center gap-1">
            <input type="radio" name="kind" checked={kind === value} onChange={() => setKind(value)} />
            {value === "document" ? "Document (PDF, scan or text)" : "Site photo"}
          </label>
        ))}
      </div>
      <input
        key={inputKey}
        type="file"
        aria-label="Choose a file"
        accept={kind === "photo" ? PHOTO_ACCEPT : DOCUMENT_ACCEPT}
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        className="block text-xs"
      />
      <div className="flex flex-wrap gap-2">
        {kind === "document" ? (
          <input
            aria-label="Attachment name"
            placeholder="attachment name, e.g. title_search"
            value={attachment}
            onChange={(e) => setAttachment(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_"))}
            className="w-64 rounded border border-slate-300 px-2 py-1 font-mono text-xs"
          />
        ) : (
          <input
            aria-label="Caption"
            placeholder="caption, e.g. Kitchen"
            value={caption}
            onChange={(e) => setCaption(e.target.value)}
            className="w-64 rounded border border-slate-300 px-2 py-1 text-xs"
          />
        )}
        <Button type="submit" variant="secondary" loading={upload.isPending} disabled={!file}>
          Upload and read
        </Button>
      </div>
      {upload.error && (
        <p role="alert" className="text-xs text-red-700">
          {upload.error instanceof ApiError ? upload.error.message : "Upload failed."}
        </p>
      )}
    </form>
  );
}
