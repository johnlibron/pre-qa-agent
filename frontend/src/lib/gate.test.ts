import type { Info } from "./api";
import { judgeName, saveModel, savedModel } from "./gate";

beforeEach(() => localStorage.clear());

test("the saved model is used only while the API still offers it", () => {
  expect(savedModel(["offline", "ollama:qwen3:4b"])).toBeUndefined();
  saveModel("ollama:qwen3:4b");
  expect(savedModel(["offline", "ollama:qwen3:4b"])).toBe("ollama:qwen3:4b");
  expect(savedModel(["offline"])).toBeUndefined();
  expect(savedModel([])).toBeUndefined();
});

describe("judgeName", () => {
  const info = { model: "gemini:flash", models: [], fallback_model: null, offline: false } as unknown as Info;
  test("names the model, its fallback, and the picker when there is one", () => {
    expect(judgeName(info)).toBe("the model gemini:flash");
    expect(judgeName({ ...info, fallback_model: "ollama:qwen" })).toBe(
      "the model gemini:flash (or ollama:qwen if it can't be reached)",
    );
    expect(judgeName({ ...info, models: ["gemini:flash", "gemini:pro"] })).toBe(
      "the model gemini:flash, or the one chosen next to Analyse",
    );
    expect(judgeName({ ...info, offline: true })).toBe("the offline stand-in (no model is set up)");
  });
});
