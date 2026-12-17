import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api, ApiError } from "@/lib/api";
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
  record: {
    type: "expense_claim",
    tags: [],
    client: null,
    fields: {},
    sections: { summary: "A trip." },
    text: "A trip.",
    attachments: {},
    photos: [],
  },
  whole_floats: [],
};
const totalRule = {
  id: "EXP-001",
  title: "The claim states its total",
  bucket: "code",
  severity: "critical",
  pack: "expense",
  section: "summary",
  applies_to: ["expense_claim"],
  tags: null,
  clients: null,
  requires: [],
  disabled: false,
  wording: "The claim doesn't state its total.",
  when: { absent: "$.fields.total_claimed" },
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
    rules: jest.fn().mockResolvedValue([]),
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

test("Retry the rest re-sends only the batch the model didn't answer", async () => {
  setup({
    plan: jest.fn().mockResolvedValue(plan([["EXP-009"], ["EXP-010"]])),
    evaluate: jest.fn(async (_id: string, ids: string[]) => {
      if (ids.includes("EXP-010")) throw new Error("The model's quota is spent.");
      return batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed" })));
    }),
  });
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  const note = await screen.findByTestId("retry-rest");
  expect(note).toHaveTextContent("1 rule could not be checked");
  expect(note).toHaveTextContent("The model's quota is spent.");
  (api.evaluate as jest.Mock)
    .mockClear()
    .mockImplementation(async (_id: string, ids: string[]) =>
      batch(ids.map((id) => finding({ rule_id: id, bucket: "llm", status: "passed" }))),
    );
  await userEvent.click(screen.getByRole("button", { name: "Retry the rest" }));
  await waitFor(() => expect(screen.queryByTestId("retry-rest")).not.toBeInTheDocument());
  expect((api.evaluate as jest.Mock).mock.calls.map((c) => c[1])).toEqual([["EXP-010"]]);
  expect(api.saveRun).toHaveBeenCalledTimes(2);
});

test("when the API can't be reached, the code checks run in the browser with the rules it last loaded", async () => {
  localStorage.clear();
  const unreachable = jest.fn().mockRejectedValue(new ApiError("The Pre-QA API isn't reachable.", 0));
  setup({ rules: jest.fn().mockResolvedValue([totalRule]), quick: unreachable, plan: unreachable });
  await waitFor(() => expect(localStorage.getItem("preqa.offline-rules")).toContain("EXP-001"));
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  const note = await screen.findByTestId("offline-note");
  expect(note).toHaveTextContent("1 check ran in this browser");
  expect(screen.getByTestId("analysis-status")).toHaveTextContent("Checked in this browser");
  expect(note).toHaveTextContent("Nothing was saved");
  expect(screen.getByText("The claim doesn't state its total.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Fix this" })).not.toBeInTheDocument();
  expect(api.saveRun).not.toHaveBeenCalled();
});

test("with no rules kept on this device, an unreachable API still says so", async () => {
  localStorage.clear();
  const unreachable = jest.fn().mockRejectedValue(new ApiError("The Pre-QA API isn't reachable.", 0));
  setup({ rules: unreachable, quick: unreachable, plan: unreachable });
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  expect(await screen.findByText("The Pre-QA API isn't reachable.")).toBeInTheDocument();
  expect(screen.queryByTestId("offline-note")).not.toBeInTheDocument();
});

test("analysing again says what changed since the last check", async () => {
  setup({
    quick: jest
      .fn()
      .mockResolvedValueOnce({
        report_id: "EXP-1002",
        findings: [finding(), finding({ rule_id: "EXP-002" })],
        checked: CHECKED,
      })
      .mockResolvedValueOnce({
        report_id: "EXP-1002",
        findings: [finding({ status: "passed" }), finding({ rule_id: "EXP-002" })],
        checked: CHECKED,
      }),
    plan: jest.fn().mockResolvedValue(plan([])),
  });
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  await screen.findByText("Done");
  expect(screen.queryByTestId("changes")).not.toBeInTheDocument(); // nothing to compare with yet
  await userEvent.click(screen.getByRole("button", { name: /^Analyse again/ }));
  const changes = await screen.findByTestId("changes");
  expect(changes).toHaveTextContent("Since the last check");
  expect(changes).toHaveTextContent("Fixed: EXP-001 The claimed total equals the sum of the lines");
  expect(changes).toHaveTextContent("New: none");
  expect(changes).toHaveTextContent("Still flagged: 1");
});

test("a failed analysis in between doesn't move what the next one is compared with", async () => {
  const quick = jest
    .fn()
    .mockResolvedValueOnce({ report_id: "EXP-1002", findings: [finding()], checked: CHECKED })
    .mockRejectedValueOnce(new ApiError("Pre-QA is switched off for this report type.", 403))
    .mockResolvedValueOnce({ report_id: "EXP-1002", findings: [finding({ status: "passed" })], checked: CHECKED });
  setup({ quick, plan: jest.fn().mockResolvedValue(plan([])) });
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  await screen.findByText("Done");
  await userEvent.click(screen.getByRole("button", { name: /^Analyse again/ }));
  await screen.findByText("Pre-QA is switched off for this report type.");
  expect(screen.queryByTestId("changes")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /^Analyse again/ }));
  const changes = await screen.findByTestId("changes");
  expect(changes.closest('[role="status"]')).toHaveAttribute("data-testid", "changes-region");
  expect(changes).toHaveTextContent("Fixed: EXP-001");
});

test("a different model between the two checks is said, since some differences may be the model's", async () => {
  setup({
    plan: jest
      .fn()
      .mockResolvedValueOnce({ ...plan([]), model: "model-a" })
      .mockResolvedValueOnce({ ...plan([]), model: "model-b" }),
  });
  await userEvent.click(await screen.findByRole("button", { name: /^Analyse/ }));
  await screen.findByText("Done");
  await userEvent.click(screen.getByRole("button", { name: /^Analyse again/ }));
  expect(await screen.findByTestId("changes")).toHaveTextContent(
    "Judged by a different model (model-a, then model-b), so some differences may be the model's.",
  );
});

test("the live region is on the page before the note fills it, so a screen reader announces it", async () => {
  setup({ plan: jest.fn().mockResolvedValue(plan([])) });
  const region = await screen.findByTestId("changes-region");
  expect(region).toHaveAttribute("role", "status");
  expect(region).toBeEmptyDOMElement();
  await userEvent.click(screen.getByRole("button", { name: /^Analyse/ }));
  await screen.findByText("Done");
  await userEvent.click(screen.getByRole("button", { name: /^Analyse again/ }));
  expect(await screen.findByTestId("changes")).toBeInTheDocument();
  expect(screen.getByTestId("changes-region")).toBe(region); // the same element, filled in
});
