import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api } from "@/lib/api";
import { batch, finding, plan, run } from "@/test/fixtures";
import { PreQaPanel } from "./PreQaPanel";

jest.mock("@/lib/api", () => ({ ...jest.requireActual("@/lib/api"), api: {} }));

const CHECKED = { report: "r", rules: "u" };
const detail = {
  report: {
    id: "EXP-1002",
    title: "A claim",
    type: "expense_claim",
    tags: [],
    note: "",
    fields: {},
    sections: [{ id: "summary", title: "Summary", body: "A trip." }],
    attachments: {},
    photos: [],
    files: [],
  },
  source: "sample",
  pages: [{ number: 1, id: "summary", title: "Summary", body: "A trip." }],
  inputs: [],
  files: [],
};
const valid = { report_id: "EXP-1002", valid: true, problems: [], can_override: true, override_min_reason: 10 };

function setup(overrides: Record<string, unknown> = {}) {
  const held: { release?: () => void } = {};
  Object.assign(api, {
    validation: jest.fn().mockResolvedValue(valid),
    features: jest.fn().mockResolvedValue({
      report_id: "EXP-1002",
      pre_qa: true,
      release_override: true,
      validation_override: true,
      models: [],
    }),
    report: jest.fn().mockResolvedValue(detail),
    gate: jest.fn().mockRejectedValue(new Error("no gate in this test")),
    quick: jest.fn().mockResolvedValue({ report_id: "EXP-1002", findings: [finding()], checked: CHECKED }),
    plan: jest.fn().mockResolvedValue(plan([["EXP-009"]])),
    evaluate: jest.fn(
      () =>
        new Promise((resolve) => {
          held.release = () => resolve(batch([finding({ rule_id: "EXP-009", bucket: "llm", status: "passed" })]));
        }),
    ),
    saveRun: jest.fn().mockResolvedValue(run()),
    saveReport: jest.fn().mockResolvedValue(detail),
    ...overrides,
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PreQaPanel reportId="EXP-1002" onSelect={jest.fn()} />
    </QueryClientProvider>,
  );
  return held;
}

test("Fix this waits until the analysis has finished", async () => {
  const held = setup();
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  await screen.findByTestId("finding-EXP-001");
  expect(screen.queryByRole("button", { name: "Fix this" })).not.toBeInTheDocument(); // still judging
  held.release?.();
  expect(await screen.findByRole("button", { name: "Fix this" })).toBeInTheDocument();
});

test("a fix that breaks the report's schema is saved but not analysed", async () => {
  const held = setup();
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  held.release?.();
  await userEvent.click(await screen.findByRole("button", { name: "Fix this" }));
  (api.validation as jest.Mock).mockResolvedValue({
    ...valid,
    valid: false,
    problems: [{ path: "summary", message: "is empty" }],
  });
  await userEvent.clear(screen.getByLabelText("Text of Summary"));
  await userEvent.click(screen.getByRole("button", { name: "Save and analyse again" }));
  await waitFor(() => expect(api.saveReport).toHaveBeenCalled());
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(api.quick).toHaveBeenCalledTimes(1); // only the first analysis
});

test("if the validation check fails after a save, the report is still analysed, and validation is read once", async () => {
  const held = setup();
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  held.release?.();
  await userEvent.click(await screen.findByRole("button", { name: "Fix this" }));
  const before = (api.validation as jest.Mock).mock.calls.length;
  (api.validation as jest.Mock).mockRejectedValue(new Error("network down"));
  await userEvent.type(screen.getByLabelText("Text of Summary"), " Checked.");
  await userEvent.click(screen.getByRole("button", { name: "Save and analyse again" }));
  await waitFor(() => expect(api.quick).toHaveBeenCalledTimes(2));
  expect((api.validation as jest.Mock).mock.calls.length - before).toBe(1);
});
