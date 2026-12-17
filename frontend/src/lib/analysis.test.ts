import {
  compareFindings,
  countLabel,
  groupFindings,
  retryFailed,
  runAnalysis,
  sortFindings,
  type AnalysisState,
} from "./analysis";
import { ApiError } from "./api";
import { batch, finding, plan, run } from "@/test/fixtures";

const CHECKED = { report: "r-hash", rules: "u-hash" };

function fakeApi(batches: string[][]) {
  const calls: string[][] = [];
  const api = {
    quick: jest.fn().mockResolvedValue({ report_id: "EXP-1002", findings: [finding()], checked: CHECKED }),
    plan: jest.fn().mockResolvedValue(plan(batches)),
    evaluate: jest.fn(async (_id: string, ids: string[]) => {
      calls.push(ids);
      return batch(
        ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed", decided_by: "model" })),
        {
          cached: ids[0] === "EXP-012",
        },
      );
    }),
    saveRun: jest.fn().mockResolvedValue(run()),
  };
  return { api, calls };
}

test("quick cards first, then the first batch alone, then the rest in parallel, then save", async () => {
  const { api, calls } = fakeApi([["EXP-009"], ["EXP-010"], ["EXP-011"], ["EXP-012"]]);
  const states: AnalysisState[] = [];
  const final = await runAnalysis(api, "EXP-1002", (s) => states.push(s), { parallel: 2 });

  expect(states[1].phase).toBe("judging");
  expect(states[1].findings.map((f) => f.rule_id)).toEqual(["EXP-001"]);
  expect(states[1].pending).toEqual(["EXP-009", "EXP-010", "EXP-011", "EXP-012"]);
  expect(calls).toEqual([["EXP-009"], ["EXP-010"], ["EXP-011"], ["EXP-012"]]);

  expect(final.phase).toBe("done");
  expect(final.pending).toEqual([]);
  expect(final.findings).toHaveLength(5);
  expect(final.batchesDone).toBe(4);
  expect(final.inputTokens).toBe(400);
  expect(final.cachedBatches).toBe(1);
  expect(api.saveRun).toHaveBeenCalledWith(
    expect.objectContaining({ report_id: "EXP-1002", input_tokens: 400, checked: CHECKED }),
  );
  expect(final.run?.id).toBe("run-1");
});

test("a report with no LLM rules goes straight to saving", async () => {
  const { api } = fakeApi([]);
  const final = await runAnalysis(api, "EXP-1002", () => {});
  expect(api.evaluate).not.toHaveBeenCalled();
  expect(final.phase).toBe("done");
});

test("an API failure stops the run with its message", async () => {
  const { api } = fakeApi([["EXP-009"]]);
  api.evaluate.mockRejectedValueOnce(new Error("The Pre-QA API isn't reachable."));
  const final = await runAnalysis(api, "EXP-1002", () => {});
  expect(final.phase).toBe("error");
  expect(final.error).toBe("The Pre-QA API isn't reachable.");
  expect(api.saveRun).not.toHaveBeenCalled();
});

test("the chosen model and a validation override go with every request", async () => {
  const { api } = fakeApi([["EXP-011"], ["EXP-012"]]);
  const override = { by: "Sam Reviewer", reason: "The approver is on leave this week." };
  await runAnalysis(api, "EXP-1002", () => {}, { model: "ollama:qwen3:4b", validationOverride: override });
  expect(api.quick).toHaveBeenCalledWith("EXP-1002", override);
  expect(api.plan).toHaveBeenCalledWith("EXP-1002", "ollama:qwen3:4b");
  expect(api.evaluate).toHaveBeenCalledWith("EXP-1002", ["EXP-011"], override, "ollama:qwen3:4b");
  expect(api.evaluate).toHaveBeenCalledWith("EXP-1002", ["EXP-012"], override, "ollama:qwen3:4b");
  expect(api.saveRun).toHaveBeenCalledWith(expect.objectContaining({ validation_override: override }));
});

test("findings sort flagged critical first, could-not-run before passed", () => {
  const sorted = sortFindings([
    finding({ rule_id: "A-003", status: "passed" }),
    finding({ rule_id: "A-002", status: "not_run" }),
    finding({ rule_id: "A-004", severity: "warning" }),
    finding({ rule_id: "A-001" }),
  ]);
  expect(sorted.map((f) => f.rule_id)).toEqual(["A-001", "A-004", "A-002", "A-003"]);
  const groups = groupFindings(sorted);
  expect([groups.critical.length, groups.warning.length, groups.notRun.length, groups.passed.length]).toEqual([
    1, 1, 1, 1,
  ]);
});

test("a group's count says how many are still open, counting only findings that block", () => {
  const override = { rule_id: "VAL-008", by: "Sam", reason: "Checked by phone.", created_at: "2026-12-16T01:00:00Z" };
  const notRun = [
    finding({ rule_id: "VAL-008", severity: "critical", status: "not_run" }),
    finding({ rule_id: "VAL-010", severity: "warning", status: "not_run" }),
  ];
  const blocker = { title: "", message: "", status: "not_run" };
  expect(countLabel(notRun, [])).toBe("2");
  expect(countLabel(notRun, [{ ...blocker, rule_id: "VAL-008", override: null }])).toBe("2");
  expect(countLabel(notRun, [{ ...blocker, rule_id: "VAL-008", override }])).toBe(
    "0 open, 1 overridden, 1 not blocking",
  );
  const critical = [finding({ rule_id: "A", severity: "critical" }), finding({ rule_id: "B", severity: "critical" })];
  const blockers = [
    { ...blocker, rule_id: "A", override: null },
    { ...blocker, rule_id: "B", override: { ...override, rule_id: "B" } },
  ];
  expect(countLabel(critical, blockers)).toBe("1 open, 1 overridden");
});

test("a batch the fallback answered names it and says why", async () => {
  const { api } = fakeApi([["EXP-009"], ["EXP-010"]]);
  const reason = "gemini:flash is unavailable: the daily quota is spent.";
  api.evaluate.mockImplementation(async (_id: string, ids: string[]) =>
    batch(
      ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed", decided_by: "model" })),
      {
        model: ids[0] === "EXP-010" ? "ollama:qwen2.5:7b" : "gemini:flash",
        fallback: ids[0] === "EXP-010" ? reason : null,
      },
    ),
  );
  const final = await runAnalysis(api, "EXP-1002", () => {});
  expect(final.fallback).toBe(reason);
  expect(api.saveRun).toHaveBeenCalledWith(expect.objectContaining({ model: "ollama:qwen2.5:7b" }));
});

function flakyApi(batches: string[][], failing: string[]) {
  const { api, calls } = fakeApi(batches);
  const answer = api.evaluate.getMockImplementation()!;
  api.evaluate.mockImplementation(async (id: string, ids: string[]) => {
    if (ids.some((rid) => failing.includes(rid))) {
      calls.push(ids);
      throw new Error("The model's quota is spent.");
    }
    return answer(id, ids);
  });
  return { api, calls };
}

test("a batch the model doesn't answer becomes could-not-run cards, and the rest is saved", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"], ["EXP-011"]], ["EXP-010"]);
  const final = await runAnalysis(api, "EXP-1002", () => {});
  expect(final.phase).toBe("done");
  expect(final.failed).toEqual([["EXP-010"]]);
  const card = final.findings.find((f) => f.rule_id === "EXP-010")!;
  expect(card.status).toBe("not_run");
  expect(card.reason).toContain("The model's quota is spent.");
  expect(final.findings.find((f) => f.rule_id === "EXP-011")?.status).toBe("passed");
  const saved = api.saveRun.mock.calls[0][0];
  expect(saved.findings.map((f: { rule_id: string }) => f.rule_id)).toContain("EXP-010");
});

test("when every batch fails, nothing is saved and the reason is shown", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"]], ["EXP-009", "EXP-010"]);
  const final = await runAnalysis(api, "EXP-1002", () => {});
  expect(final.phase).toBe("error");
  expect(final.error).toContain("The model's quota is spent.");
  expect(api.saveRun).not.toHaveBeenCalled();
});

test("Retry the rest sends only the failed batches, then saves the completed run", async () => {
  const { api, calls } = flakyApi([["EXP-009"], ["EXP-010"], ["EXP-011"]], ["EXP-010"]);
  const first = await runAnalysis(api, "EXP-1002", () => {});
  api.evaluate.mockImplementation(async (_id: string, ids: string[]) => {
    calls.push(ids);
    return batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed", decided_by: "model" })));
  });
  calls.length = 0;
  const final = await retryFailed(api, "EXP-1002", first, () => {});
  expect(calls).toEqual([["EXP-010"]]);
  expect(final.phase).toBe("done");
  expect(final.failed).toEqual([]);
  expect(final.findings.filter((f) => f.rule_id === "EXP-010").map((f) => f.status)).toEqual(["passed"]);
  expect(api.saveRun).toHaveBeenCalledTimes(2);
});

test("a retry counts batches from where the first press left off, and saves only its own spend", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"], ["EXP-011"]], ["EXP-010"]);
  const first = await runAnalysis(api, "EXP-1002", () => {});
  expect(first.batchesDone).toBe(2);
  api.evaluate.mockImplementation(async (_id: string, ids: string[]) =>
    batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed", decided_by: "model" }))),
  );
  const states: AnalysisState[] = [];
  const final = await retryFailed(api, "EXP-1002", first, (s) => states.push(s));
  expect(states[0].batchesDone).toBe(2);
  expect(final.batchesDone).toBe(final.batchesTotal);
  const firstSave = api.saveRun.mock.calls[0][0];
  const retrySave = api.saveRun.mock.calls[1][0];
  expect(retrySave.cost_usd).toBeCloseTo(final.costUsd - firstSave.cost_usd);
  expect(retrySave.input_tokens).toBe(final.inputTokens - firstSave.input_tokens);
});

test("a retry the model doesn't answer either keeps the saved run and the button", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"]], ["EXP-010"]);
  const first = await runAnalysis(api, "EXP-1002", () => {});
  const final = await retryFailed(api, "EXP-1002", first, () => {});
  expect(final.phase).toBe("done");
  expect(final.run).toEqual(first.run);
  expect(final.failed).toEqual([["EXP-010"]]);
  expect(final.findings.find((f) => f.rule_id === "EXP-010")?.status).toBe("not_run");
  expect(api.saveRun).toHaveBeenCalledTimes(1);
});

test("a retry whose save fails keeps the saved run, and a restored run keeps its own time", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"]], ["EXP-010"]);
  let clock = 0;
  const now = () => (clock += 1000);
  const first = await runAnalysis(api, "EXP-1002", () => {}, { now });
  api.saveRun.mockRejectedValueOnce(new Error("The Pre-QA API isn't reachable."));
  api.evaluate.mockImplementation(async (_id: string, ids: string[]) =>
    batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed" }))),
  );
  const failedSave = await retryFailed(api, "EXP-1002", first, () => {}, { now });
  expect(failedSave.run).toEqual(first.run);
  expect(failedSave.failed).toEqual([["EXP-010"]]);
  expect(failedSave.error).toBe("The Pre-QA API isn't reachable.");
  expect(failedSave.durationMs).toBe(first.durationMs);
});

test("a retried run saves its own time, as it saves its own spend", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"]], ["EXP-010"]);
  let clock = 0;
  const now = () => (clock += 1000);
  const first = await runAnalysis(api, "EXP-1002", () => {}, { now });
  api.evaluate.mockImplementation(async (_id: string, ids: string[]) =>
    batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed" }))),
  );
  clock += 60_000; // the reviewer waits a minute before retrying
  await retryFailed(api, "EXP-1002", first, () => {}, { now });
  expect(api.saveRun.mock.calls[1][0].duration_ms).toBeLessThan(10_000);
});

test("a second retry the model doesn't answer drops the first retry's save error", async () => {
  const { api } = flakyApi([["EXP-009"], ["EXP-010"]], ["EXP-010"]);
  const first = await runAnalysis(api, "EXP-1002", () => {});
  api.evaluate.mockImplementation(async (_id: string, ids: string[]) =>
    batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed" }))),
  );
  api.saveRun.mockRejectedValueOnce(new Error("The Pre-QA API isn't reachable."));
  const saveFailed = await retryFailed(api, "EXP-1002", first, () => {});
  api.evaluate.mockImplementation(async () => {
    throw new Error("The model timed out.");
  });
  const final = await retryFailed(api, "EXP-1002", saveFailed, () => {});
  expect(final.error).toBeNull();
  expect(final.findings.find((f) => f.rule_id === "EXP-010")?.reason).toContain("The model timed out.");
});

test("when the API can't be reached, the code checks run on this device and nothing is saved", async () => {
  const { api } = fakeApi([["EXP-009"]]);
  api.quick.mockRejectedValue(new ApiError("The Pre-QA API isn't reachable at http://localhost:8200.", 0));
  const offline = jest.fn(() => ({
    findings: [finding({ rule_id: "EXP-001" }), finding({ rule_id: "EXP-002", status: "passed" })],
    rulesFrom: "2026-12-17T10:00:00.000Z",
  }));
  const final = await runAnalysis(api, "EXP-1002", () => {}, { offline });
  expect(final.phase).toBe("offline");
  expect(final.rulesFrom).toBe("2026-12-17T10:00:00.000Z");
  expect(final.findings.map((f) => f.rule_id)).toEqual(["EXP-001", "EXP-002"]);
  expect(final.error).toBeNull();
  expect(api.evaluate).not.toHaveBeenCalled();
  expect(api.saveRun).not.toHaveBeenCalled();
});

test("an API that answers with an error, or no rules kept on the device, still stops with the message", async () => {
  const { api } = fakeApi([["EXP-009"]]);
  api.quick.mockRejectedValue(new ApiError("Pre-QA is switched off for this report type.", 403));
  const offline = jest.fn(() => ({ findings: [finding()], rulesFrom: "" }));
  expect((await runAnalysis(api, "EXP-1002", () => {}, { offline })).phase).toBe("error");
  expect(offline).not.toHaveBeenCalled();
  api.quick.mockRejectedValue(new ApiError("The Pre-QA API isn't reachable at http://localhost:8200.", 0));
  const none = await runAnalysis(api, "EXP-1002", () => {}, { offline: () => null });
  expect(none.phase).toBe("error");
  expect(none.error).toContain("isn't reachable");
});

test("a network drop at save time keeps the model's answers and says so, rather than checking in the browser", async () => {
  const { api } = fakeApi([["EXP-009"]]);
  api.saveRun.mockRejectedValue(new ApiError("The Pre-QA API isn't reachable at http://localhost:8200.", 0));
  const offline = jest.fn(() => ({ findings: [finding()], rulesFrom: "" }));
  const final = await runAnalysis(api, "EXP-1002", () => {}, { offline });
  expect(offline).not.toHaveBeenCalled();
  expect(final.phase).toBe("error");
  expect(final.findings.map((f) => f.rule_id)).toContain("EXP-009");
});

test("if the browser's checks fail, the API's error shows instead of a stuck panel", async () => {
  const { api } = fakeApi([["EXP-009"]]);
  api.quick.mockRejectedValue(new ApiError("The Pre-QA API isn't reachable at http://localhost:8200.", 0));
  const final = await runAnalysis(api, "EXP-1002", () => {}, {
    offline: () => {
      throw new Error("kept rules damaged");
    },
  });
  expect(final.phase).toBe("error");
  expect(final.error).toContain("isn't reachable");
});

test("what changed since the last check: fixed, new, still flagged, couldn't check again, and the rest", () => {
  const f = (rule_id: string, status: "flagged" | "passed" | "not_run") => finding({ rule_id, status });
  const before = [f("A", "flagged"), f("B", "flagged"), f("C", "passed"), f("D", "flagged"), f("E", "passed")];
  const after = [f("A", "passed"), f("B", "flagged"), f("C", "flagged"), f("D", "not_run"), f("E", "passed")];
  const changes = compareFindings(before, after);
  expect(changes.fixed.map((x) => x.rule_id)).toEqual(["A"]);
  expect(changes.added.map((x) => x.rule_id)).toEqual(["C"]);
  expect(changes.stillFlagged.map((x) => x.rule_id)).toEqual(["B"]);
  expect(changes.uncheckable.map((x) => x.rule_id)).toEqual(["D"]);
  expect(changes.unchanged).toBe(1);
  expect(changes.firstCheck).toEqual([]);
  expect(changes.gone).toEqual([]);
});

test("rules with no result before are a first check, and rules missing now are no longer checked", () => {
  const f = (rule_id: string, status: "flagged" | "passed" | "not_run") => finding({ rule_id, status });
  // a check in the browser (no model rules) followed by one on the server, and a rule that stopped applying
  const before = [f("A", "flagged"), f("U", "not_run"), f("X", "passed")];
  const after = [f("A", "flagged"), f("U", "passed"), f("L1", "flagged"), f("L2", "passed")];
  const changes = compareFindings(before, after);
  expect(changes.added).toEqual([]);
  expect(changes.unchanged).toBe(0);
  expect(changes.firstCheck.map((x) => [x.rule_id, x.status])).toEqual([
    ["U", "passed"],
    ["L1", "flagged"],
    ["L2", "passed"],
  ]);
  expect(changes.gone.map((x) => x.rule_id)).toEqual(["X"]);
});
