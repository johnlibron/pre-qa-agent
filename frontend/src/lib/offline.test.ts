import parity from "@/test/offline-parity.json";
import type { ReportDetail, Rule } from "./api";
import { clip, evaluate, ExpressionError, markFloats, passages, resetFloats } from "./expr";
import { keptRules, keepRules, offlineChecks } from "./offline";

const rules = parity.rules as unknown as Rule[];

function detailFor(c: (typeof parity.reports)[number]): ReportDetail {
  const pages = Object.entries(c.pages).map(([id, number]) => ({ number, id, title: id, body: "" }));
  return {
    report: { id: c.report_id },
    pages,
    inputs: c.inputs,
    record: c.record,
    whole_floats: c.whole_floats,
  } as unknown as ReportDetail;
}

describe("the browser's code checks give the server's answers", () => {
  test.each(parity.expressions.map((c, i) => [i, c] as const))("expression case %i", (_i, c) => {
    let answer: unknown;
    resetFloats();
    markFloats(c.record, c.whole_floats);
    markFloats(c.item, c.item_whole_floats);
    try {
      answer = evaluate(c.expression, c.record, c.item);
    } catch {
      answer = "error";
    }
    expect(answer).toEqual(c.answer);
  });

  test.each(parity.refused.map((c, i) => [i, c] as const))(
    "refused case %i: the browser won't risk an answer the server might not give",
    (_i, c) => {
      resetFloats();
      markFloats(c.record, c.whole_floats);
      expect(() => evaluate(c.expression, c.record, c.item)).toThrow(ExpressionError);
    },
  );

  test.each(parity.passages.map((c, i) => [i, c] as const))("passages and clip, case %i", (_i, c) => {
    expect(passages(c.text, c.limit)).toEqual(c.pieces);
    expect(clip(c.text, c.limit)).toEqual(c.clip);
  });

  test.each(parity.reports.map((c) => [c.report_id, c] as const))("report %s", (_id, c) => {
    const found = offlineChecks(rules, detailFor(c))
      .map((f) => ({
        rule_id: f.rule_id,
        status: f.status,
        page: f.page,
        evidence: f.evidence,
        decided_by: f.decided_by,
        classifier: f.classifier.map((a) => ({ probability: a.probability, matched: a.matched, passage: a.passage })),
      }))
      .sort((a, b) => a.rule_id.localeCompare(b.rule_id));
    expect(found).toEqual(c.findings);
  });
});

test("offline findings say where they were decided, and rules that read the data but break it can't run", () => {
  const c = parity.reports.find((r) => r.report_id === "EXP-1002")!;
  const broken = { ...rules[0], id: "EXP-099", applies_to: [c.record.type], when: { lt: ["$.text", 3] } } as Rule;
  const found = offlineChecks([broken], detailFor(c));
  expect(found).toEqual([
    expect.objectContaining({
      rule_id: "EXP-099",
      status: "not_run",
      reason: expect.stringContaining("couldn't read"),
    }),
  ]);
});

test("the rules are kept on the device, live code and text rules only", () => {
  localStorage.clear();
  expect(keptRules()).toBeNull();
  const llm = { ...rules[0], id: "EXP-050", bucket: "llm", when: null } as Rule;
  keepRules([...rules, llm], new Date("2026-12-17T10:00:00Z"));
  const kept = keptRules()!;
  expect(kept.rules.map((r) => r.id)).toEqual(rules.map((r) => r.id));
  expect(kept.savedAt).toBe("2026-12-17T10:00:00.000Z");
});

test("rules kept in a shape this version can't read are ignored", () => {
  localStorage.setItem("preqa.offline-rules", "{}");
  expect(keptRules()).toBeNull();
  localStorage.setItem("preqa.offline-rules", '{"savedAt": "x", "rules": [{"id": 1}]}');
  expect(keptRules()).toBeNull();
  localStorage.setItem("preqa.offline-rules", "not json");
  expect(keptRules()).toBeNull();
});

test("without the server's whole-float paths, a sum whose answer depends on them can't run in the browser", () => {
  const c = parity.reports.find((r) => r.report_id === "EXP-1002")!;
  const record = JSON.parse(JSON.stringify(c.record));
  record.fields.lines = [{ amount: 3 }, { amount: 0.1 }, { amount: 0.2 }];
  record.fields.total_claimed = 3.29;
  const exp001 = rules.find((r) => r.id === "EXP-001")!;
  const detail = { ...detailFor(c), record, whole_floats: undefined } as unknown as ReportDetail;
  expect(offlineChecks([exp001], detail)).toEqual([
    expect.objectContaining({ status: "not_run", reason: expect.stringContaining("may be ints or floats") }),
  ]);
  // told that 3 is an int, the browser answers as the server does: 3.3000000000000003 isn't within 0.01 of 3.29
  const told = { ...detail, record: JSON.parse(JSON.stringify(record)), whole_floats: [] } as unknown as ReportDetail;
  expect(offlineChecks([exp001], told)[0].status).toBe("flagged");
});

test("float marks from an earlier report don't carry over to a later one that shares its objects", () => {
  const lines = [{ amount: 3 }, { amount: 0.1 }, { amount: 0.2 }];
  const expression = { sum: ["$.fields.lines", "amount"] };
  resetFloats();
  markFloats({ fields: { lines } }, [["fields", "lines", 0, "amount"]]); // 3.0 on the server
  expect(evaluate(expression, { fields: { lines } })).toBe(3.3);
  resetFloats(); // a later detail reuses the same lines object, where 3 is now an int
  markFloats({ fields: { lines } }, []);
  expect(evaluate(expression, { fields: { lines } })).toBe(3.3000000000000003);
});

test("one item the browser can't write out leaves that rule's evidence empty, not every result lost", () => {
  const c = parity.reports.find((r) => r.report_id === "EXP-1002")!;
  const record = JSON.parse(JSON.stringify(c.record));
  record.fields.lines = [{ description: "x", amount: 5, monthly: { "1": 100 } }];
  const rule = {
    ...rules[0],
    id: "EXP-098",
    applies_to: [record.type],
    requires: [],
    when: { any: ["$.fields.lines", { and: [{ gt: ["@.amount", 1] }, { present: "@.monthly" }] }] },
  } as Rule;
  const found = offlineChecks([rule], { ...detailFor(c), record, whole_floats: [] } as unknown as ReportDetail);
  expect(found).toEqual([expect.objectContaining({ rule_id: "EXP-098", status: "flagged", evidence: "" })]);
});
