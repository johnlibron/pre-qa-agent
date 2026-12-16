import type { Gate } from "./api";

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
    case "blocked":
      return `Blocked: ${gate.open} critical finding${gate.open === 1 ? "" : "s"} to fix or override.`;
  }
}

/** Overrides can change only while the gate is open. */
export function canChange(gate: Gate | undefined): boolean {
  return gate?.state === "blocked" || gate?.state === "ready";
}
