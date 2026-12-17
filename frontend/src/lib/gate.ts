import type { Gate, Info } from "./api";

const REVIEWER_KEY = "preqa.reviewer";

/** The reviewer's name, kept in this browser so overrides and releases are signed without retyping it. */
export function savedReviewer(): string {
  try {
    return localStorage.getItem(REVIEWER_KEY) ?? "";
  } catch {
    return "";
  }
}

export function saveReviewer(name: string): void {
  try {
    localStorage.setItem(REVIEWER_KEY, name);
  } catch {
    // private mode: the name is just not remembered
  }
}

const MODEL_KEY = "preqa.model";

/** The model this browser last chose, if the API still offers it; otherwise the API's default. */
export function savedModel(models: string[]): string | undefined {
  try {
    const model = localStorage.getItem(MODEL_KEY);
    return model && models.includes(model) ? model : undefined;
  } catch {
    return undefined;
  }
}

export function saveModel(model: string): void {
  try {
    localStorage.setItem(MODEL_KEY, model);
  } catch {
    // private mode: the choice is just not remembered
  }
}

export function headline(gate: Gate): string {
  switch (gate.state) {
    case "released":
      return `Released by ${gate.released?.by}`;
    case "stale":
      return gate.reason;
    case "ready":
      return gate.blockers.length
        ? `Ready to release: every critical finding is overridden (${gate.blockers.length}).`
        : "Ready to release: no critical findings.";
    case "blocked": {
      const open = gate.blockers.filter((b) => b.override === null);
      const notRun = open.filter((b) => b.status === "not_run").length;
      const found = open.length - notRun;
      const findings = `${found} critical finding${found === 1 ? "" : "s"}`;
      if (!notRun) return `Blocked: ${findings} to fix or override.`;
      const checks = `${notRun} critical check${notRun === 1 ? "" : "s"}`;
      if (!found)
        return `Blocked: ${checks} couldn't run. See the card${notRun === 1 ? "" : "s"} for why, or override.`;
      return `Blocked: ${findings} and ${checks} that couldn't run, to fix or override.`;
    }
  }
}

/** Overrides can change only while the gate is open. */
export function canChange(gate: Gate | undefined): boolean {
  return gate?.state === "blocked" || gate?.state === "ready";
}

/** Who reads an LLM rule on Analyse: the model (and its fallback, or the picker), or the offline stand-in. */
export function judgeName(info: Info | undefined): string {
  if (!info) return "the model";
  if (info.offline) return "the offline stand-in (no model is set up)";
  if (info.models.length > 1) return `the model ${info.model}, or the one chosen next to Analyse`;
  return `the model ${info.model}${info.fallback_model ? ` (or ${info.fallback_model} if it can't be reached)` : ""}`;
}
