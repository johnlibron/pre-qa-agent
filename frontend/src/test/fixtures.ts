import type { Batch, Finding, Plan, Run } from "@/lib/api";

export function finding(overrides: Partial<Finding> = {}): Finding {
  return {
    rule_id: "EXP-001",
    title: "The claimed total equals the sum of the lines",
    bucket: "code",
    severity: "critical",
    pack: "expense-claim",
    status: "flagged",
    message: "The total claimed doesn't equal the sum of the expense lines.",
    reason: "",
    page: 1,
    evidence: "",
    values: [],
    decided_by: "code",
    verdict: null,
    classifier: [],
    unanswered: false,
    ...overrides,
  };
}

export const plan = (batches: string[][]): Plan => ({
  report_id: "EXP-1002",
  model: "offline",
  batches,
  llm_rules: batches.flat().length,
  waiting: batches
    .flat()
    .map((id) =>
      finding({
        rule_id: id,
        bucket: "llm",
        status: "not_run",
        reason: "The model didn't answer this rule.",
        unanswered: true,
      }),
    ),
});

export const batch = (findings: Finding[], overrides: Partial<Batch> = {}): Batch => ({
  findings,
  model: "offline",
  input_tokens: 100,
  output_tokens: 20,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  cost_usd: 0.001,
  cached: false,
  fallback: null,
  ...overrides,
});

export const run = (overrides: Partial<Run> = {}): Run => ({
  id: "run-1",
  created_at: "2026-12-01T10:00:00Z",
  report_id: "EXP-1002",
  report_title: "Client visit",
  model: "offline",
  flagged_critical: 1,
  flagged_warning: 0,
  passed: 0,
  not_run: 0,
  input_tokens: 0,
  output_tokens: 0,
  cost_usd: 0,
  duration_ms: 10,
  duplicate: false,
  findings: [],
  feedback: [],
  overrides: [],
  released: null,
  validation_override: null,
  ...overrides,
});
