import { z } from "zod";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8200";

export const Bucket = z.enum(["code", "text", "llm"]);
export const Severity = z.enum(["critical", "warning"]);
export const Status = z.enum(["flagged", "passed", "not_run"]);

export const FindingSchema = z.object({
  rule_id: z.string(),
  title: z.string(),
  bucket: Bucket,
  severity: Severity,
  pack: z.string(),
  status: Status,
  message: z.string(),
  reason: z.string(),
  page: z.number().nullable(),
  evidence: z.string(),
  values: z.array(z.object({ label: z.string(), value: z.string() })),
  decided_by: z.enum(["code", "classifier", "model", "model+code", "offline", "offline+code"]).nullable(),
  unanswered: z.boolean().default(false),
  verdict: z.enum(["manual_review", "no_concern"]).nullable(),
  classifier: z.array(
    z.object({
      question: z.string(),
      probability: z.number(),
      matched: z.array(z.string()),
      engine: z.string().default("phrases"),
      passage: z.string().default(""),
    }),
  ),
});
export type Finding = z.infer<typeof FindingSchema>;

const Source = z.enum(["sample", "edited", "uploaded"]);

export const ReportSummarySchema = z.object({
  id: z.string(),
  title: z.string(),
  type: z.string(),
  tags: z.array(z.string()),
  client: z.string().nullable().default(null),
  note: z.string(),
  source: Source,
});
export type ReportSummary = z.infer<typeof ReportSummarySchema>;

export const ReportSchema = z.object({
  id: z.string(),
  title: z.string(),
  type: z.string(),
  tags: z.array(z.string()),
  client: z.string().nullish(),
  note: z.string(),
  fields: z.record(z.string(), z.unknown()),
  sections: z.array(z.object({ id: z.string(), title: z.string(), body: z.string() })),
  attachments: z.record(z.string(), z.string()),
  photos: z
    .array(
      z.object({
        id: z.string(),
        caption: z.string(),
        date_stamp: z.string().nullable(),
        stamp_text: z.string(),
      }),
    )
    .default([]),
  files: z
    .array(z.object({ path: z.string(), attachment: z.string().nullable(), photo: z.string().nullable() }))
    .default([]),
});
export type Report = z.infer<typeof ReportSchema>;

export const FileInfoSchema = z.object({
  id: z.string(),
  report_id: z.string(),
  source: z.enum(["sample", "uploaded"]),
  kind: z.enum(["document", "photo"]),
  attachment: z.string().nullable(),
  caption: z.string(),
  filename: z.string(),
  content_type: z.string(),
  size: z.number(),
  method: z.string(),
  pages: z.number(),
  ocr_pages: z.number(),
  text: z.string(),
  date_stamp: z.string().nullable(),
  stamp_text: z.string(),
  notes: z.array(z.string()),
});
export type FileInfo = z.infer<typeof FileInfoSchema>;

export const ReportDetailSchema = z.object({
  report: ReportSchema,
  source: Source,
  pages: z.array(z.object({ number: z.number(), id: z.string(), title: z.string(), body: z.string() })),
  inputs: z.array(z.string()),
  files: z.array(FileInfoSchema).default([]),
  record: z.record(z.string(), z.unknown()).default({}), // what the code checks read, for running them offline
  // the 10.0s JSON turns into 10; without it the browser can't tell them from ints, and refuses where that matters
  whole_floats: z.array(z.array(z.union([z.string(), z.number()]))).optional(),
});
export type ReportDetail = z.infer<typeof ReportDetailSchema>;

export const RuleSchema = z.object({
  id: z.string(),
  title: z.string(),
  bucket: Bucket,
  severity: Severity,
  pack: z.string(),
  section: z.string().nullable(),
  applies_to: z.array(z.string()),
  tags: z.array(z.string()).nullable(),
  clients: z.array(z.string()).nullable().default(null),
  requires: z.array(z.string()),
  disabled: z.boolean(),
  wording: z.string(),
  when: z.unknown(),
  value_check: z.object({ label: z.string(), path: z.string(), tolerance: z.number() }).nullable(),
  has_offline: z.boolean(),
  offline: z.record(z.string(), z.unknown()).nullable(),
  body: z.string(),
  file: z.string(),
  prose_hash: z.string(),
  compiled_from: z.string().nullable().default(null),
  stale: z.boolean().default(false),
  source: z.enum(["bundled", "custom"]),
  markdown: z.string(),
  release: z.enum(["live", "added", "changed", "deleted"]).default("live"),
});
export type Rule = z.infer<typeof RuleSchema>;

const ChangeSchema = z.object({ rule_id: z.string(), kind: z.enum(["added", "changed", "deleted"]), title: z.string() });
export type RuleChange = z.infer<typeof ChangeSchema>;
const GateCheckSchema = z.object({
  name: z.string(),
  passed: z.boolean(),
  details: z.array(z.string()),
  notes: z.array(z.string()),
});
export const ReleaseGateSchema = z.object({ passed: z.boolean(), checks: z.array(GateCheckSchema) });
export type ReleaseGateResult = z.infer<typeof ReleaseGateSchema>;
const RuleReleaseSchema = z.object({
  id: z.number(),
  created_at: z.string(),
  by: z.string(),
  note: z.string(),
  kind: z.enum(["initial", "publish", "rollback"]),
  rules: z.number(),
  changes: z.array(ChangeSchema),
  gate: ReleaseGateSchema.nullable(),
});
export type RuleRelease = z.infer<typeof RuleReleaseSchema>;
const RuleReleasesSchema = z.object({ live: z.number(), pending: z.array(ChangeSchema), releases: z.array(RuleReleaseSchema) });
const PublishSchema = z.object({ release: RuleReleaseSchema.nullable(), gate: ReleaseGateSchema });

export type RuleDraft = {
  id: string;
  title: string;
  bucket: z.infer<typeof Bucket>;
  severity: z.infer<typeof Severity>;
  pack: string;
  section: string | null;
  applies_to: string[];
  tags: string[] | null;
  clients: string[] | null;
  requires: string[];
  disabled: boolean;
  when: unknown;
  value_check: { label: string; path: string; tolerance: number } | null;
  offline: Record<string, unknown> | null;
  wording: string;
  body: string;
  compiled_from?: string | null;
};

export type CompileRequest = {
  title: string;
  body: string;
  applies_to: string[];
  tags: string[] | null;
  clients: string[] | null;
  requires: string[];
};

export const CompiledSchema = z.object({
  bucket: Bucket,
  when: z.unknown(),
  wording: z.string(),
  explanation: z.string(),
  compiled_from: z.string(),
  trials: z.array(z.object({ report_id: z.string(), title: z.string(), status: z.string(), reason: z.string() })),
  model: z.string(),
  input_tokens: z.number(),
  output_tokens: z.number(),
  attempts: z.number(),
});
export type Compiled = z.infer<typeof CompiledSchema>;

export const RuleTrialSchema = z.object({
  report_id: z.string(),
  applies: z.boolean(),
  finding: FindingSchema.nullable(),
  model: z.string(),
  cost_usd: z.number(),
});
export type RuleTrial = z.infer<typeof RuleTrialSchema>;

export const InfoSchema = z.object({
  model: z.string(),
  models: z.array(z.string()).default([]),
  fallback_model: z.string().nullable().default(null),
  offline: z.boolean(),
  rules: z.number(),
  llm_rules: z.number(),
  packs: z.array(z.string()),
  report_types: z.array(z.string()),
  batch_max_rules: z.number(),
  classifier: z.string().default("phrases"),
  ocr: z.string().nullable().default(null),
  system_prompt: z.string().default(""),
});
export type Info = z.infer<typeof InfoSchema>;

const CheckedSchema = z.object({ report: z.string(), rules: z.string() });
export type Checked = z.infer<typeof CheckedSchema>;
export const QuickSchema = z.object({ report_id: z.string(), findings: z.array(FindingSchema), checked: CheckedSchema });
export const PlanSchema = z.object({
  report_id: z.string(),
  model: z.string(),
  batches: z.array(z.array(z.string())),
  llm_rules: z.number(),
  waiting: z.array(FindingSchema).default([]),
});
export type Plan = z.infer<typeof PlanSchema>;

export const BatchSchema = z.object({
  findings: z.array(FindingSchema),
  model: z.string(),
  fallback: z.string().nullable().default(null),
  input_tokens: z.number(),
  output_tokens: z.number(),
  cache_read_tokens: z.number(),
  cache_write_tokens: z.number(),
  cost_usd: z.number(),
  cached: z.boolean(),
});
export type Batch = z.infer<typeof BatchSchema>;

const FeedbackSchema = z.object({
  id: z.string(),
  created_at: z.string(),
  rule_id: z.string(),
  mark: z.enum(["wrong", "fixed", "useful"]),
  note: z.string().nullable(),
});
export type Feedback = z.infer<typeof FeedbackSchema>;
export type Mark = Feedback["mark"];

const OverrideSchema = z.object({ rule_id: z.string(), by: z.string(), reason: z.string(), created_at: z.string() });
export type Override = z.infer<typeof OverrideSchema>;
const ReleaseSchema = z.object({ by: z.string(), released_at: z.string() });

export const GateSchema = z.object({
  run_id: z.string(),
  report_id: z.string(),
  state: z.enum(["blocked", "ready", "released", "stale"]),
  reason: z.string(),
  blockers: z.array(
    z.object({
      rule_id: z.string(),
      title: z.string(),
      message: z.string(),
      status: z.string(),
      override: OverrideSchema.nullable(),
    }),
  ),
  open: z.number(),
  released: ReleaseSchema.nullable(),
  override_min_reason: z.number(),
  can_override: z.boolean().default(true),
});
export type Gate = z.infer<typeof GateSchema>;

export const RunSchema = z.object({
  id: z.string(),
  created_at: z.string(),
  report_id: z.string(),
  report_title: z.string(),
  model: z.string(),
  flagged_critical: z.number(),
  flagged_warning: z.number(),
  passed: z.number(),
  not_run: z.number(),
  input_tokens: z.number(),
  output_tokens: z.number(),
  cost_usd: z.number(),
  duration_ms: z.number(),
  duplicate: z.boolean(),
  findings: z.array(FindingSchema),
  feedback: z.array(FeedbackSchema),
  overrides: z.array(OverrideSchema).default([]),
  released: ReleaseSchema.nullable().default(null),
  validation_override: z
    .object({
      by: z.string(),
      reason: z.string(),
      problems: z.array(z.object({ path: z.string(), message: z.string() })),
    })
    .nullable()
    .default(null),
});
export type Run = z.infer<typeof RunSchema>;

const ProblemSchema = z.object({ path: z.string(), message: z.string() });
export type Problem = z.infer<typeof ProblemSchema>;
export const ValidationSchema = z.object({
  report_id: z.string(),
  valid: z.boolean(),
  problems: z.array(ProblemSchema),
  can_override: z.boolean(),
  override_min_reason: z.number(),
});
export type Validation = z.infer<typeof ValidationSchema>;
export type ValidationOverride = { by: string; reason: string };

export const SwitchSchema = z.object({
  name: z.string(),
  title: z.string(),
  description: z.string(),
  on: z.boolean(),
  report_types: z.array(z.string()).nullable(),
  default: z.boolean(),
  changed_by: z.string().nullable(),
  changed_at: z.string().nullable(),
});
export type Switch = z.infer<typeof SwitchSchema>;
export const FeaturesSchema = z.object({
  report_id: z.string(),
  pre_qa: z.boolean(),
  release_override: z.boolean(),
  validation_override: z.boolean(),
  models: z.array(z.string()),
});
export type Features = z.infer<typeof FeaturesSchema>;

export type FileUpload = { file: File; kind: "document" | "photo"; attachment: string; caption: string };

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, schema: z.ZodType<T>, init?: RequestInit): Promise<T> {
  let response: Response;
  const json = !(init?.body instanceof FormData);
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { ...(json ? { "Content-Type": "application/json" } : {}), ...init?.headers },
    });
  } catch {
    throw new ApiError(`The Pre-QA API isn't reachable at ${API_URL}.`, 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`).join("; ")
          : `Request failed (${response.status})`;
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return schema.parse(await response.json());
}

const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const api = {
  info: () => request("/info", InfoSchema),
  reports: () => request("/reports", z.array(ReportSummarySchema)),
  report: (id: string) => request(`/reports/${encodeURIComponent(id)}`, ReportDetailSchema),
  saveReport: (report: Report) =>
    request(`/reports/${encodeURIComponent(report.id)}`, ReportDetailSchema, {
      method: "PUT",
      body: JSON.stringify(report),
    }),
  resetReport: (id: string) => request(`/reports/${encodeURIComponent(id)}`, z.undefined(), { method: "DELETE" }),
  uploadFile: (reportId: string, upload: FileUpload) => {
    const form = new FormData();
    form.append("file", upload.file);
    form.append("kind", upload.kind);
    if (upload.kind === "document") form.append("attachment", upload.attachment);
    form.append("caption", upload.caption);
    return request(`/reports/${encodeURIComponent(reportId)}/files`, FileInfoSchema, { method: "POST", body: form });
  },
  deleteFile: (reportId: string, fileId: string) =>
    request(`/reports/${encodeURIComponent(reportId)}/files/${encodeURIComponent(fileId)}`, z.undefined(), {
      method: "DELETE",
    }),
  fileUrl: (reportId: string, fileId: string) =>
    `${API_URL}/reports/${encodeURIComponent(reportId)}/files/${encodeURIComponent(fileId)}/content`,
  rules: () => request("/rules", z.array(RuleSchema)),
  draftRules: () => request("/rules?view=draft", z.array(RuleSchema)),
  ruleReleases: () => request("/releases", RuleReleasesSchema),
  checkRelease: () => request("/releases/check", ReleaseGateSchema, { method: "POST" }),
  publishRelease: (by: string, note: string) => request("/releases", PublishSchema, post({ by, note })),
  rollBack: (releaseId: number, by: string) => request(`/releases/${releaseId}/rollback`, RuleReleaseSchema, post({ by })),
  discardDrafts: () => request("/releases/pending", z.undefined(), { method: "DELETE" }),
  createRule: (draft: RuleDraft) => request("/rules", RuleSchema, post(draft)),
  updateRule: (id: string, draft: RuleDraft) =>
    request(`/rules/${encodeURIComponent(id)}`, RuleSchema, { method: "PUT", body: JSON.stringify(draft) }),
  deleteRule: (id: string) => request(`/rules/${encodeURIComponent(id)}`, z.undefined(), { method: "DELETE" }),
  compileRule: (req: CompileRequest) => request("/rules/compile", CompiledSchema, post(req)),
  tryRule: (draft: RuleDraft, reportId: string) =>
    request("/rules/try", RuleTrialSchema, post({ rule: draft, report_id: reportId })),
  switches: () => request("/switches", z.array(SwitchSchema)),
  setSwitch: (name: string, body: { on: boolean; report_types: string[] | null; by: string }) =>
    request(`/switches/${encodeURIComponent(name)}`, SwitchSchema, { method: "PUT", body: JSON.stringify(body) }),
  features: (reportId: string) => request(`/reports/${encodeURIComponent(reportId)}/features`, FeaturesSchema),
  validation: (reportId: string) => request(`/reports/${encodeURIComponent(reportId)}/validation`, ValidationSchema),
  quick: (reportId: string, override?: ValidationOverride) =>
    request("/evaluations/quick", QuickSchema, post({ report_id: reportId, validation_override: override })),
  plan: (reportId: string, model?: string) => request("/evaluations/plan", PlanSchema, post({ report_id: reportId, model })),
  evaluate: (reportId: string, ruleIds: string[], override?: ValidationOverride, model?: string) =>
    request("/evaluations", BatchSchema, post({ report_id: reportId, rule_ids: ruleIds, validation_override: override, model })),
  saveRun: (body: {
    report_id: string;
    model: string;
    findings: Finding[];
    checked: Checked;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
    duration_ms: number;
    validation_override?: ValidationOverride;
  }) => request("/runs", RunSchema, post(body)),
  runs: (reportId?: string) =>
    request(`/runs${reportId ? `?report_id=${encodeURIComponent(reportId)}` : ""}`, z.array(RunSchema)),
  feedback: (runId: string, ruleId: string, mark: Mark) =>
    request(`/runs/${runId}/feedback`, FeedbackSchema, post({ rule_id: ruleId, mark })),
  gate: (runId: string) => request(`/runs/${encodeURIComponent(runId)}/gate`, GateSchema),
  override: (runId: string, body: { rule_id: string; by: string; reason: string }) =>
    request(`/runs/${encodeURIComponent(runId)}/overrides`, GateSchema, post(body)),
  overrideAll: (runId: string, body: { by: string; reason: string; rule_ids: string[] }) =>
    request(`/runs/${encodeURIComponent(runId)}/overrides/all`, GateSchema, post(body)),
  withdrawOverride: (runId: string, ruleId: string) =>
    request(`/runs/${encodeURIComponent(runId)}/overrides/${encodeURIComponent(ruleId)}`, GateSchema, {
      method: "DELETE",
    }),
  release: (runId: string, by: string) => request(`/runs/${encodeURIComponent(runId)}/release`, GateSchema, post({ by })),
  exportUrl: () => `${API_URL}/runs/export.csv`,
};

export type Api = typeof api;
