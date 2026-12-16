import { api, ApiError } from "./api";

afterEach(() => jest.restoreAllMocks());

test("parses responses with the schema", async () => {
  jest.spyOn(global, "fetch").mockResolvedValue(
    Response.json({ model: "offline", offline: true, rules: 2, llm_rules: 1, packs: ["p"], report_types: ["t"], batch_max_rules: 3 }),
  );
  await expect(api.info()).resolves.toMatchObject({ model: "offline", offline: true });
});

test("turns FastAPI errors into readable messages", async () => {
  jest.spyOn(global, "fetch").mockResolvedValue(Response.json({ detail: "No report X" }, { status: 404 }));
  await expect(api.report("X")).rejects.toEqual(new ApiError("No report X", 404));

  jest
    .spyOn(global, "fetch")
    .mockResolvedValue(Response.json({ detail: [{ loc: ["body", "id"], msg: "Field required" }] }, { status: 422 }));
  await expect(api.reports()).rejects.toThrow("id: Field required");
});

test("says so when the API can't be reached", async () => {
  jest.spyOn(global, "fetch").mockRejectedValue(new TypeError("fetch failed"));
  await expect(api.info()).rejects.toThrow(/isn't reachable/);
});
