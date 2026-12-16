import { saveModel, savedModel } from "./gate";

beforeEach(() => localStorage.clear());

test("the saved model is used only while the API still offers it", () => {
  expect(savedModel(["offline", "ollama:qwen3:4b"])).toBeUndefined();
  saveModel("ollama:qwen3:4b");
  expect(savedModel(["offline", "ollama:qwen3:4b"])).toBe("ollama:qwen3:4b");
  expect(savedModel(["offline"])).toBeUndefined();
  expect(savedModel([])).toBeUndefined();
});
