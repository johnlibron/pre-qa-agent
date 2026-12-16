import { emptyForm, switchBucket, TEMPLATES, toDraft } from "./rule-form";

const valid = { ...emptyForm(["expense_claim"]), id: "ACME-001", title: "Big claims", wording: "A big claim." };

test("the starting template for each bucket is already a valid draft", () => {
  for (const bucket of ["code", "text", "llm"] as const) {
    const result = toDraft(switchBucket(valid, bucket));
    expect(result).toHaveProperty("draft");
  }
});

test("a draft carries parsed JSON and comma lists", () => {
  const result = toDraft({ ...valid, tags: "a, b ,", requires: "receipts", section: " summary " });
  if (!("draft" in result)) throw new Error(result.error);
  expect(result.draft.when).toEqual({ gt: ["$.fields.total_claimed", 5000] });
  expect(result.draft.tags).toEqual(["a", "b"]);
  expect(result.draft.requires).toEqual(["receipts"]);
  expect(result.draft.section).toBe("summary");
});

test("mistakes come back as sentences a person can act on", () => {
  expect(toDraft({ ...valid, id: "acme1" })).toEqual({ error: expect.stringMatching(/^Rule id/) });
  expect(toDraft({ ...valid, when: "{gt: [" })).toEqual({ error: expect.stringMatching(/When to flag isn't valid JSON/) });
  expect(toDraft({ ...valid, appliesTo: [] })).toEqual({ error: "Choose at least one report type." });
  const llm = switchBucket(valid, "llm");
  expect(toDraft({ ...llm, valueCheck: { label: "Total", path: "fields.total", tolerance: "0" } })).toEqual({
    error: expect.stringMatching(/value check needs/),
  });
});

test("switching bucket keeps edited expressions but swaps untouched templates", () => {
  expect(switchBucket(valid, "text").when).toBe(TEMPLATES.text.when);
  const edited = { ...valid, when: '{"absent": "$.fields.approver"}' };
  expect(switchBucket(edited, "text").when).toBe(edited.when);
  const llm = toDraft(switchBucket(edited, "llm"));
  if (!("draft" in llm)) throw new Error(llm.error);
  expect(llm.draft.when).toBeNull();
});

test("a compiled expression keeps the hash of its text, and an LLM rule never sends one", () => {
  const compiled = { ...valid, compiledFrom: "abc123def456", compiledBody: valid.body.trim() };
  const code = toDraft(compiled);
  expect("draft" in code && code.draft.compiled_from).toBe("abc123def456");
  const llm = toDraft({ ...switchBucket(compiled, "llm"), wording: "x" });
  expect("draft" in llm && llm.draft.compiled_from).toBeNull();
});
