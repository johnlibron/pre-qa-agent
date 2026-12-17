import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReportDetail } from "@/lib/api";
import { finding } from "@/test/fixtures";
import { FixDialog } from "./FixDialog";

const detail: ReportDetail = {
  report: {
    id: "VAL-1",
    title: "A valuation",
    type: "property_valuation",
    tags: [],
    note: "",
    fields: {},
    sections: [
      { id: "summary", title: "Summary", body: "A stunning home, a must-see." },
      { id: "risks", title: "Risks", body: "None." },
    ],
    attachments: {},
    photos: [],
    files: [],
  },
  source: "sample",
  pages: [
    { number: 1, id: "summary", title: "Summary", body: "A stunning home, a must-see." },
    { number: 2, id: "risks", title: "Risks", body: "None." },
  ],
  inputs: [],
  files: [],
} as unknown as ReportDetail;

const llm = finding({ rule_id: "VAL-013", bucket: "llm", page: 1, message: "Sales talk.", evidence: "must-see" });

test("fixing a finding edits only its page and saves the report", async () => {
  const onSave = jest.fn().mockResolvedValue(undefined);
  const onClose = jest.fn();
  render(<FixDialog finding={llm} detail={detail} onSave={onSave} onEditData={jest.fn()} onClose={onClose} />);
  expect(screen.getByTestId("fix-problem")).toHaveTextContent("Sales talk.");
  expect(screen.queryByTestId("fix-reads-data")).not.toBeInTheDocument();
  const save = screen.getByRole("button", { name: "Save and analyse again" });
  expect(save).toBeDisabled(); // nothing changed yet
  const text = screen.getByLabelText("Text of Summary");
  await userEvent.clear(text);
  await userEvent.type(text, "A three-bedroom home.");
  await userEvent.click(save);
  const saved = onSave.mock.calls[0][0];
  expect(saved.sections).toEqual([
    { id: "summary", title: "Summary", body: "A three-bedroom home." },
    { id: "risks", title: "Risks", body: "None." },
  ]);
  expect(onClose).toHaveBeenCalled();
});

test("a check that reads the report's data points to the data editor", async () => {
  const onEditData = jest.fn();
  render(
    <FixDialog
      finding={finding({ page: 2 })}
      detail={detail}
      onSave={jest.fn()}
      onEditData={onEditData}
      onClose={jest.fn()}
    />,
  );
  expect(screen.getByTestId("fix-reads-data")).toHaveTextContent("reads the report's data");
  await userEvent.click(screen.getByRole("button", { name: "Edit the report's data" }));
  expect(onEditData).toHaveBeenCalled();
});

test("a refused save stays open and says why", async () => {
  const onSave = jest.fn().mockRejectedValue(new Error("The report doesn't fit its schema."));
  const onClose = jest.fn();
  render(<FixDialog finding={llm} detail={detail} onSave={onSave} onEditData={jest.fn()} onClose={onClose} />);
  await userEvent.type(screen.getByLabelText("Text of Summary"), " More.");
  await userEvent.click(screen.getByRole("button", { name: "Save and analyse again" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("doesn't fit its schema");
  expect(onClose).not.toHaveBeenCalled();
});

test("a quote found on another page opens that page; one found nowhere says the report changed", () => {
  const moved = finding({ rule_id: "VAL-013", bucket: "llm", page: 2, evidence: "must-see" });
  const { rerender } = render(
    <FixDialog finding={moved} detail={detail} onSave={jest.fn()} onEditData={jest.fn()} onClose={jest.fn()} />,
  );
  expect(screen.getByLabelText("Text of Summary")).toBeInTheDocument();
  const gone = finding({ rule_id: "VAL-013", bucket: "llm", page: 1, evidence: "prices will soar" });
  rerender(<FixDialog finding={gone} detail={detail} onSave={jest.fn()} onEditData={jest.fn()} onClose={jest.fn()} />);
  expect(screen.getByTestId("fix-changed")).toHaveTextContent("changed since this run");
  expect(screen.queryByRole("button", { name: "Save and analyse again" })).not.toBeInTheDocument();
});

test("the dialog takes the focus, closes on Escape and gives the focus back", async () => {
  const opener = document.createElement("button");
  document.body.appendChild(opener);
  opener.focus();
  const onClose = jest.fn();
  const { unmount } = render(
    <FixDialog finding={llm} detail={detail} onSave={jest.fn()} onEditData={jest.fn()} onClose={onClose} />,
  );
  expect(screen.getByLabelText("Text of Summary")).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalled();
  unmount();
  expect(opener).toHaveFocus();
});
