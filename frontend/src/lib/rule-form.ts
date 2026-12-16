import type { Rule, RuleDraft } from "./api";

export type Bucket = RuleDraft["bucket"];

/** The rule editor's state: lists as comma-separated text and expressions as JSON text. */
export type RuleForm = {
  id: string;
  title: string;
  bucket: Bucket;
  severity: RuleDraft["severity"];
  pack: string;
  section: string;
  appliesTo: string[];
  tags: string;
  clients: string;
  requires: string;
  disabled: boolean;
  when: string;
  valueCheck: { label: string; path: string; tolerance: string };
  offline: string;
  wording: string;
  body: string;
  /** The hash of the body the expression was compiled from, and that body, to spot later edits. */
  compiledFrom: string | null;
  compiledBody: string | null;
  /** The expression the compiler wrote; the rule counts as compiled only while it's unchanged. */
  compiledWhen: string | null;
};

export const json = (value: unknown) => JSON.stringify(value, null, 2);

/** A working starting point for each bucket, so a new rule runs before anything is changed. */
export const TEMPLATES: Record<Bucket, { when: string; offline: string; body: string }> = {
  code: {
    when: json({ gt: ["$.fields.total_claimed", 5000] }),
    offline: "",
    body: "* **Trigger:** describe in plain words exactly what the expression checks.",
  },
  text: {
    when: json({
      ask: {
        text: "$.sections.summary",
        question: "Does the summary mention a refund?",
        statement: "The summary says money was refunded or reimbursed.",
        phrases: ["refund", "reimbursed", "money back"],
      },
    }),
    offline: "",
    body: "* **Flag when:** the classifier answers yes to the question.",
  },
  llm: {
    when: "",
    offline: json({ flag_when: { contains_any: ["$.sections.summary", ["tbc", "to be confirmed"]] } }),
    body: [
      "* **How to check:** what the model should read, and in which sections or attachments.",
      "* **Flag when:** the condition a reviewer would raise.",
      "* **Do not flag when:** the cases that look similar but are fine.",
    ].join("\n"),
  },
};

export function emptyForm(appliesTo: string[] = []): RuleForm {
  return {
    id: "",
    title: "",
    bucket: "code",
    severity: "warning",
    pack: "custom",
    section: "",
    appliesTo,
    tags: "",
    clients: "",
    requires: "",
    disabled: false,
    when: TEMPLATES.code.when,
    valueCheck: { label: "", path: "", tolerance: "0" },
    offline: "",
    wording: "",
    body: TEMPLATES.code.body,
    compiledFrom: null,
    compiledBody: null,
    compiledWhen: null,
  };
}

/** A form for editing a custom rule, or for copying any rule to a new id (`copy`). */
export function formFromRule(rule: Rule, offline: unknown = null, copy = false): RuleForm {
  return {
    id: copy ? "" : rule.id,
    title: copy ? `${rule.title} (copy)` : rule.title,
    bucket: rule.bucket,
    severity: rule.severity,
    pack: copy ? "custom" : rule.pack,
    section: rule.section ?? "",
    appliesTo: rule.applies_to,
    tags: rule.tags?.join(", ") ?? "",
    clients: rule.clients?.join(", ") ?? "",
    requires: rule.requires.join(", "),
    disabled: rule.disabled,
    when: rule.when === null || rule.when === undefined ? "" : json(rule.when),
    valueCheck: rule.value_check
      ? { ...rule.value_check, tolerance: String(rule.value_check.tolerance) }
      : { label: "", path: "", tolerance: "0" },
    offline: offline ? json(offline) : "",
    wording: rule.wording,
    body: rule.body,
    compiledFrom: rule.compiled_from,
    compiledBody: rule.compiled_from && !rule.stale ? rule.body : null,
    compiledWhen: rule.compiled_from ? json(rule.when) : null,
  };
}

/** Switching bucket swaps in that bucket's template, unless the expressions were already edited. */
export function switchBucket(form: RuleForm, bucket: Bucket): RuleForm {
  const untouched = form.when === TEMPLATES[form.bucket].when && form.offline === TEMPLATES[form.bucket].offline;
  const bodyUntouched = form.body === TEMPLATES[form.bucket].body || !form.body.trim();
  return {
    ...form,
    bucket,
    when: untouched ? TEMPLATES[bucket].when : bucket === "llm" ? "" : form.when,
    offline: untouched ? TEMPLATES[bucket].offline : bucket === "llm" ? form.offline : "",
    body: bodyUntouched ? TEMPLATES[bucket].body : form.body,
  };
}

export const list = (text: string) =>
  text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

function parseJson(label: string, text: string): unknown {
  try {
    return JSON.parse(text);
  } catch (e) {
    throw new Error(`${label} isn't valid JSON: ${(e as Error).message}`);
  }
}

function sameJson(a: string, b: string): boolean {
  try {
    return JSON.stringify(JSON.parse(a)) === JSON.stringify(JSON.parse(b));
  } catch {
    return false;
  }
}

/** Whether the form's expression is still the one the compiler wrote from the rule's text. */
export function isCompiled(form: RuleForm): boolean {
  return form.bucket !== "llm" && form.compiledFrom !== null && form.compiledWhen !== null && sameJson(form.when, form.compiledWhen);
}

/** The draft the API takes, or an error a person can act on. The API then validates it fully. */
export function toDraft(form: RuleForm): { draft: RuleDraft } | { error: string } {
  try {
    if (!/^[A-Z]{2,6}-\d{3}$/.test(form.id)) throw new Error("Rule id: 2 to 6 capital letters, a dash and three digits, e.g. ACME-001.");
    if (!form.title.trim()) throw new Error("Give the rule a title.");
    if (!form.appliesTo.length) throw new Error("Choose at least one report type.");
    if (!form.wording.trim()) throw new Error("Write the card text shown when the rule flags.");
    const isLlm = form.bucket === "llm";
    if (!isLlm && !form.when.trim()) throw new Error("A code or classifier rule needs a “When to flag” expression.");
    const vc = form.valueCheck;
    const hasValueCheck = isLlm && Boolean(vc.label.trim() || vc.path.trim());
    if (hasValueCheck && !(vc.label.trim() && vc.path.trim().startsWith("$."))) {
      throw new Error("A value check needs a label and a data path starting with $.");
    }
    const tags = list(form.tags);
    const clients = list(form.clients);
    return {
      draft: {
        id: form.id,
        title: form.title.trim(),
        bucket: form.bucket,
        severity: form.severity,
        pack: form.pack.trim() || "custom",
        section: form.section.trim() || null,
        applies_to: form.appliesTo,
        tags: tags.length ? tags : null,
        clients: clients.length ? clients : null,
        requires: list(form.requires),
        disabled: form.disabled,
        when: isLlm ? null : parseJson("When to flag", form.when),
        value_check: hasValueCheck ? { label: vc.label.trim(), path: vc.path.trim(), tolerance: Number(vc.tolerance) || 0 } : null,
        offline: isLlm && form.offline.trim() ? (parseJson("Offline approximation", form.offline) as Record<string, unknown>) : null,
        wording: form.wording.trim(),
        body: form.body.trim(),
        compiled_from: isCompiled(form) ? form.compiledFrom : null,
      },
    };
  } catch (e) {
    return { error: (e as Error).message };
  }
}
