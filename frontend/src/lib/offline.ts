/**
 * The code checks run in the browser, for when the API can't be reached: the same rule selection,
 * expression language and phrase matcher as the server's quick checks (backend/app/engine.py), over
 * the record the report detail carries and the rules kept on this device the last time they loaded.
 * Text rules use the phrase matcher; the server may use its machine-learning classifier instead.
 */
import { z } from "zod";
import { type Finding, type ReportDetail, type Rule, RuleSchema } from "./api";
import {
  type Answer,
  askPhrases,
  clip,
  evaluate,
  has,
  markFloats,
  own,
  pyStr,
  resetFloats,
  resolve,
  truthy,
} from "./expr";

/** What the browser needs of a rule to run it. */
const OfflineRuleSchema = RuleSchema.pick({
  id: true,
  title: true,
  bucket: true,
  severity: true,
  pack: true,
  section: true,
  applies_to: true,
  tags: true,
  clients: true,
  requires: true,
  disabled: true,
  wording: true,
  when: true,
});
export type OfflineRule = z.infer<typeof OfflineRuleSchema>;

type Record_ = Record<string, unknown>;

function applies(rule: OfflineRule, record: Record_): boolean {
  if (rule.disabled || !rule.applies_to.includes(record.type as string)) return false;
  if (rule.clients && !rule.clients.includes(record.client as string)) return false;
  const tags = (record.tags as string[]) ?? [];
  return !rule.tags || rule.tags.some((t) => tags.includes(t));
}

function missingReason(missing: string[], record: Record_): string {
  const parts: string[] = [];
  const attachments = missing.filter((name) => name !== "photos");
  if (attachments.length) {
    parts.push(`Needs the ${attachments.join(", ")} attachment, which this report doesn't carry.`);
  }
  if (missing.includes("photos")) {
    parts.push(
      truthy(record.photos)
        ? "Needs site photos with a readable date stamp: none could be read (is Tesseract installed?)."
        : "Needs site photos, which this report doesn't carry.",
    );
  }
  return parts.join(" ");
}

const LABEL_KEYS = ["caption", "address", "name", "description", "id"];

/** For an `any` rule, the list items that tripped it, each named with the fields the test read. */
function matchingItems(when: unknown, record: Record_): string {
  const single = (e: unknown, key: string) =>
    typeof e === "object" && e !== null && !Array.isArray(e) && Object.keys(e).length === 1 && key in e;
  if (single(when, "and")) when = ((when as Record_).and as unknown[]).find((e) => single(e, "any")) ?? null;
  if (!single(when, "any")) return "";
  const [path, test] = (when as Record_).any as [string, unknown];
  const fields = [...new Set(Array.from(JSON.stringify(test).matchAll(/@\.([A-Za-z0-9_]+)/g), (m) => m[1]))];
  const lines: string[] = [];
  const items = resolve(path, record);
  for (const item of Array.isArray(items) ? items : []) {
    try {
      if (!truthy(evaluate(test, record, item, null))) continue;
    } catch {
      continue;
    }
    if (typeof item !== "object" || item === null || Array.isArray(item)) continue;
    const it = item as Record_;
    try {
      const key = LABEL_KEYS.find((k) => has(it, k) && truthy(own(it, k)));
      const label = key ? pyStr(own(it, key), true) : "";
      const read = fields
        .filter((f) => has(it, f))
        .map((f) => `${f} ${pyStr(own(it, f), true)}`)
        .join(", ");
      lines.push(label ? `${label}: ${read}` : read);
    } catch {
      return ""; // the browser can't write this item as the server would: no evidence rather than different
    }
  }
  return Array.from(lines.join("; ")).slice(0, 500).join("");
}

/** Every code and text rule that applies to the report, decided in the browser. */
export function offlineChecks(rules: OfflineRule[], detail: ReportDetail): Finding[] {
  const record = detail.record as Record_;
  resetFloats();
  if (detail.whole_floats) markFloats(record, detail.whole_floats);
  const pageOf = new Map(detail.pages.map((p) => [p.id, p.number]));
  const card = (rule: OfflineRule, status: Finding["status"], extra: Partial<Finding> = {}): Finding => ({
    rule_id: rule.id,
    title: rule.title,
    bucket: rule.bucket,
    severity: rule.severity,
    pack: rule.pack,
    status,
    message: status === "flagged" ? rule.wording : rule.title,
    reason: "",
    page: rule.section ? (pageOf.get(rule.section) ?? null) : null,
    evidence: "",
    values: [],
    decided_by: null,
    verdict: null,
    classifier: [],
    unanswered: false,
    ...extra,
  });

  const decided: Finding[] = [];
  const notRun: Finding[] = [];
  for (const rule of rules) {
    if (rule.bucket === "llm" || !applies(rule, record)) continue;
    const missing = rule.requires.filter((name) => !detail.inputs.includes(name));
    if (missing.length) {
      notRun.push(card(rule, "not_run", { reason: missingReason(missing, record) }));
      continue;
    }
    const answers: Answer[] = [];
    const asker = (text: string, spec: Record<string, unknown>) => {
      const answer = askPhrases(text, spec);
      answers.push(answer);
      return answer.probability;
    };
    let flagged: boolean;
    try {
      flagged = truthy(evaluate(rule.when, record, null, asker));
    } catch (error) {
      decided.push(card(rule, "not_run", { reason: `The check couldn't read the data: ${(error as Error).message}` }));
      continue;
    }
    decided.push(
      card(rule, flagged ? "flagged" : "passed", {
        decided_by: rule.bucket === "text" ? "classifier" : "code",
        classifier: answers.map((a) => ({ ...a, passage: clip(a.passage) })),
        evidence: flagged ? matchingItems(rule.when, record) : "",
      }),
    );
  }
  return [...decided, ...notRun];
}

const KEY = "preqa.offline-rules";

const KeptRulesSchema = z.object({ savedAt: z.string(), rules: z.array(OfflineRuleSchema) });
export type KeptRules = z.infer<typeof KeptRulesSchema>;

/** Keep the live code and text rules on this device, for the checks to run when the API can't be reached. */
export function keepRules(rules: Rule[], at = new Date()): void {
  try {
    const kept: KeptRules = {
      savedAt: at.toISOString(),
      rules: rules.filter((r) => r.bucket !== "llm").map((r) => OfflineRuleSchema.parse(r)),
    };
    localStorage.setItem(KEY, JSON.stringify(kept));
  } catch {
    // storage full or blocked: the checks just can't run offline
  }
}

export function keptRules(): KeptRules | null {
  try {
    const raw = localStorage.getItem(KEY);
    const parsed = raw ? KeptRulesSchema.safeParse(JSON.parse(raw)) : null;
    return parsed?.success ? parsed.data : null; // kept by an older version, or damaged: as if none were kept
  } catch {
    return null;
  }
}
