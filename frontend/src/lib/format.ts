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
};

export const BUCKET_LABEL: Record<string, string> = {
  code: "Code",
  text: "Code + classifier",
  llm: "LLM judgement",
};
