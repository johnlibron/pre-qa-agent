import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { finding } from "@/test/fixtures";
import { FindingCard } from "./FindingCard";

test("a flagged LLM finding shows its reason, evidence and how it was decided", async () => {
  const onSelect = jest.fn();
  const f = finding({
    rule_id: "EXP-011",
    bucket: "llm",
    reason: "Receipts total read as 2,794.50; the data on file says 3,120.00.",
    evidence: "Receipts total: $2,794.50",
    values: [{ label: "Receipts total", value: "2,794.50" }],
    decided_by: "model+code",
  });
  render(<FindingCard finding={f} onSelect={onSelect} />);
  expect(screen.getByText("LLM judgement")).toBeInTheDocument();
  expect(screen.getByText(/the data on file says 3,120.00/)).toBeInTheDocument();
  expect(screen.getByText("“Receipts total: $2,794.50”")).toBeInTheDocument();
  expect(screen.getByText(/Decided by: LLM \+ code check/)).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: /Show on page 1/ }));
  expect(onSelect).toHaveBeenCalledWith(f);
});

test("reviewers can mark a finding once the run is saved", async () => {
  const onMark = jest.fn();
  render(<FindingCard finding={finding()} onMark={onMark} mark="useful" />);
  expect(screen.getByRole("button", { name: "Useful" })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(screen.getByRole("button", { name: "Wrong" }));
  expect(onMark).toHaveBeenCalledWith(expect.objectContaining({ rule_id: "EXP-001" }), "wrong");
});

test("classifier answers are shown with their probability and the engine that gave them", () => {
  render(
    <FindingCard
      finding={finding({
        bucket: "text",
        decided_by: "classifier",
        classifier: [
          { question: "Alcohol?", probability: 0.98, matched: [], engine: "nli:nli-deberta-v3-base", passage: "" },
          { question: "Alcohol?", probability: 0.7, matched: ["wine"], engine: "phrases", passage: "" },
        ],
      })}
    />,
  );
  expect(
    screen.getByText(/Classifier \(NLI model nli-deberta-v3-base\): “Alcohol\?” → yes \(98%\)/),
  ).toBeInTheDocument();
  expect(screen.getByText(/Classifier \(phrase matcher\): “Alcohol\?” → yes \(70%\)/)).toHaveTextContent(
    "matched wine",
  );
});

test("a check cleared by a written explanation quotes the passage that cleared it", () => {
  const passage = "The garage photo was taken at the previous inspection; the staining was unchanged.";
  render(
    <FindingCard
      finding={finding({
        rule_id: "VAL-015",
        bucket: "text",
        status: "passed",
        decided_by: "classifier",
        classifier: [
          {
            question: "Explained?",
            probability: 0.7,
            matched: ["taken at the previous inspection"],
            engine: "phrases",
            passage,
          },
        ],
      })}
    />,
  );
  expect(screen.getByTestId("classifier-passage")).toHaveTextContent(passage);
});

test("an LLM rule settled by the offline stand-in never claims a model judged it", () => {
  render(<FindingCard finding={finding({ rule_id: "VAL-009", bucket: "llm", decided_by: "offline" })} />);
  expect(screen.getByText("LLM rule · offline")).toBeInTheDocument();
  expect(screen.queryByText("LLM judgement")).not.toBeInTheDocument();
  expect(screen.getByText(/Decided by: Offline stand-in \(no model call\)/)).toBeInTheDocument();
});

test("the feedback marks ask whether the finding was right and say what each means", () => {
  render(<FindingCard finding={finding({ status: "flagged" })} onMark={jest.fn()} />);
  expect(screen.getByRole("group", { name: /Mark/ })).toHaveTextContent("Was this right?");
  expect(screen.getByRole("button", { name: "Wrong" })).toHaveAttribute("title", expect.stringMatching(/false alarm/));
});

test("a check that could not run shows its severity, and a warning says it needs no override", () => {
  const { rerender } = render(<FindingCard finding={finding({ status: "not_run", severity: "warning" })} />);
  expect(screen.getByText("warning")).toBeInTheDocument();
  expect(screen.getByText(/doesn't hold the release/)).toBeInTheDocument();
  rerender(<FindingCard finding={finding({ status: "not_run", severity: "critical" })} />);
  expect(screen.getByText("critical")).toBeInTheDocument();
  expect(screen.queryByText(/doesn't hold the release/)).not.toBeInTheDocument();
});

test("Fix this is offered on a flagged finding that isn't overridden", async () => {
  const onFix = jest.fn();
  const { rerender } = render(<FindingCard finding={finding({ status: "flagged" })} onFix={onFix} />);
  await userEvent.click(screen.getByRole("button", { name: "Fix this" }));
  expect(onFix).toHaveBeenCalledWith(expect.objectContaining({ rule_id: "EXP-001" }));
  rerender(<FindingCard finding={finding({ status: "not_run" })} onFix={onFix} />);
  expect(screen.queryByRole("button", { name: "Fix this" })).not.toBeInTheDocument();
});
