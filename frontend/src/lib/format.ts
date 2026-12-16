export const usd = (value: number) =>
  value === 0 ? "$0" : value < 0.01 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;

export const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

export const tokens = (n: number) => n.toLocaleString("en-US");

export const dateTime = (iso: string) =>
  new Date(iso).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });

export const humanize = (id: string) => id.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase());

export const DECIDED_BY: Record<string, string> = {
  code: "Code",
  classifier: "Text classifier",
  model: "LLM",
  "model+code": "LLM + code check",
  offline: "Offline stand-in (no model call): the rule's rough approximation in code",
  "offline+code": "Offline stand-in (no model call) + code check",
};

export const isOffline = (decidedBy: string | null) => Boolean(decidedBy?.startsWith("offline"));

export const BUCKET_LABEL: Record<string, string> = {
  code: "Code",
  text: "Code + classifier",
  llm: "LLM judgement",
};

/** "nli:nli-deberta-v3-base" → "NLI model nli-deberta-v3-base"; "phrases" → "phrase matcher". */
export const classifierLabel = (engine: string) =>
  engine.startsWith("nli:") ? `NLI model ${engine.slice(4)}` : engine === "phrases" ? "phrase matcher" : engine;

export const READ_BY: Record<string, string> = {
  ocr: "OCR",
  "text-layer": "PDF text",
  "text-layer+ocr": "PDF text + OCR",
  text: "text file",
  none: "not read",
};

export const fileSize = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
