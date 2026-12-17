import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Api, FileInfo, ReportDetail, Rule } from "@/lib/api";
import { neededInputs, ReportFiles } from "./ReportFiles";

const file = (overrides: Partial<FileInfo>): FileInfo => ({
  id: "sample-0",
  report_id: "VAL-1",
  source: "sample",
  kind: "document",
  attachment: "title_search",
  caption: "",
  filename: "title.png",
  content_type: "image/png",
  size: 86_000,
  method: "ocr",
  pages: 1,
  ocr_pages: 1,
  text: "Area: 612 sqm",
  date_stamp: null,
  stamp_text: "",
  notes: [],
  ...overrides,
});

const detail = (files: FileInfo[], inputs: string[] = []): ReportDetail => ({
  report: {
    id: "VAL-1",
    title: "A valuation",
    type: "property_valuation",
    tags: [],
    note: "",
    fields: { inspection_date: "2026-11-12" },
    sections: [],
    attachments: {},
    photos: [],
    files: [],
  },
  source: "sample",
  pages: [],
  inputs,
  files,
  record: {},
  whole_floats: [],
});

function setup(files: FileInfo[], client: Partial<Api> = {}, inputs: string[] = []) {
  const api = {
    fileUrl: (r: string, f: string) => `http://api/${r}/${f}`,
    ...client,
  } as Api;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ReportFiles detail={detail(files, inputs)} client={api} />
    </QueryClientProvider>,
  );
  return api;
}

test("documents show how they were read, link to the original and reveal the text", () => {
  setup([
    file({}),
    file({
      id: "sample-1",
      filename: "strata.pdf",
      attachment: "strata_report",
      method: "text-layer",
      text: "Capital works fund",
      notes: ["Page 2 is a scan and OCR is unavailable: Tesseract isn't installed."],
    }),
  ]);
  expect(screen.getByRole("link", { name: "title.png" })).toHaveAttribute("href", "http://api/VAL-1/sample-0");
  expect(screen.getByText("OCR")).toBeInTheDocument();
  expect(screen.getByText("PDF text")).toBeInTheDocument();
  expect(screen.getByText(/Page 2 is a scan/)).toBeInTheDocument();
  expect(screen.getByText("Area: 612 sqm")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
});

test("a photo whose stamp is not the inspection date is called out", () => {
  setup([
    file({
      id: "p1",
      kind: "photo",
      attachment: null,
      caption: "Front",
      date_stamp: "2026-11-12",
      stamp_text: "2026/11/12 10:42",
    }),
    file({
      id: "p2",
      kind: "photo",
      attachment: null,
      caption: "Garage wall",
      date_stamp: "2025-03-04",
      source: "uploaded",
    }),
  ]);
  expect(screen.getByAltText("Front")).toHaveAttribute("src", "http://api/VAL-1/p1");
  expect(screen.getByText("Date stamp: 2026-11-12")).not.toHaveClass("text-red-700");
  expect(screen.getByText("Date stamp: 2025-03-04 (inspection 2026-11-12)")).toHaveClass("text-red-700");
  expect(screen.getByRole("button", { name: "Remove title.png" })).toBeInTheDocument();
});

test("uploading sends the file with its kind and attachment name", async () => {
  const uploadFile = jest.fn().mockResolvedValue(file({}));
  setup([], { uploadFile });
  const upload = new File(["hello"], "levy.txt", { type: "text/plain" });
  fireEvent.change(screen.getByLabelText("Choose a file"), {
    target: { files: [upload] },
  });
  fireEvent.change(screen.getByLabelText("Attachment name"), {
    target: { value: "Strata Report" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload and read" }));
  await waitFor(() =>
    expect(uploadFile).toHaveBeenCalledWith("VAL-1", {
      file: upload,
      kind: "document",
      attachment: "strata_report",
      caption: "",
    }),
  );
});

const rule = (id: string, requires: string[], extra: Partial<Rule> = {}) =>
  ({ id, requires, applies_to: ["property_valuation"], clients: null, tags: null, disabled: false, ...extra }) as Rule;

test("the documents the checks need are listed as added or missing, and Add it picks one for the upload", async () => {
  const rules = jest
    .fn()
    .mockResolvedValue([
      rule("VAL-008", ["title_search"]),
      rule("VAL-014", ["title_search"]),
      rule("VAL-011", ["strata_report"]),
      rule("VAL-015", ["photos"]),
      rule("INC-012", ["witness_statements"], { applies_to: ["incident_report"] }),
      rule("VAL-099", ["valuer_licence"], { disabled: true }),
    ]);
  setup([file({})], { rules }, ["title_search"]);
  const needed = await screen.findByTestId("needed-inputs");
  expect(needed).toHaveTextContent("Title search");
  expect(needed).toHaveTextContent("needed by VAL-008, VAL-014");
  expect(needed).toHaveTextContent("Strata report");
  expect(needed).not.toHaveTextContent("Witness statements"); // another report type's rule
  expect(needed).not.toHaveTextContent("Valuer licence"); // a switched-off rule
  expect(screen.getAllByText("added")).toHaveLength(1);
  expect(screen.getAllByText("missing")).toHaveLength(2);
  expect(screen.getByLabelText("What is it?")).toHaveValue("strata_report"); // the first missing one
  fireEvent.click(screen.getByRole("button", { name: "Add photos" }));
  expect(screen.getByLabelText("What is it?")).toHaveValue("__photo");
  expect(screen.getByLabelText("Caption")).toBeInTheDocument();
});

test("Upload and read says what it is waiting for", () => {
  setup([]);
  expect(screen.getByRole("button", { name: "Upload and read" })).toBeDisabled();
  expect(screen.getByText("Choose a file first.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Choose a file"), {
    target: { files: [new File(["x"], "permit.pdf", { type: "application/pdf" })] },
  });
  expect(screen.getByTestId("chosen-file")).toHaveTextContent("permit.pdf");
  expect(screen.getByText("Name the document first.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Attachment name"), { target: { value: "building_permit" } });
  expect(screen.getByRole("button", { name: "Upload and read" })).toBeEnabled();
});

test("only rules that would run on this report count: their type, tags and client", () => {
  const report = detail([]);
  expect(
    neededInputs(
      [
        rule("VAL-011", ["strata_report"], { tags: ["strata"] }),
        rule("ANY-001", ["site_plan"], { applies_to: [] }),
        rule("VAL-008", ["title_search"], { tags: ["residential", "strata"] }),
      ],
      { ...report, report: { ...report.report, tags: ["residential"] } },
    ),
  ).toEqual([{ name: "title_search", rules: ["VAL-008"] }]);
});

test("a file that was added but couldn't be read isn't called missing", async () => {
  const rules = jest.fn().mockResolvedValue([rule("VAL-015", ["photos"]), rule("VAL-008", ["title_search"])]);
  setup(
    [
      file({ id: "p1", kind: "photo", attachment: null, date_stamp: null, method: "none" }),
      file({ id: "d1", attachment: "title_search", method: "none", text: "" }),
    ],
    { rules },
  );
  const needed = await screen.findByTestId("needed-inputs");
  expect(needed).not.toHaveTextContent("missing");
  expect(screen.getAllByText("added, but couldn't be read")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: /^Add/ })).not.toBeInTheDocument();
});

test("a file chosen on one report isn't carried to the next", () => {
  const client = { fileUrl: () => "", uploadFile: jest.fn() } as unknown as Api;
  const qc = new QueryClient();
  const { rerender } = render(
    <QueryClientProvider client={qc}>
      <ReportFiles detail={detail([])} client={client} />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText("Choose a file"), { target: { files: [new File(["x"], "a.pdf")] } });
  expect(screen.getByTestId("chosen-file")).toHaveTextContent("a.pdf");
  const other = detail([]);
  rerender(
    <QueryClientProvider client={qc}>
      <ReportFiles detail={{ ...other, report: { ...other.report, id: "VAL-2" } }} client={client} />
    </QueryClientProvider>,
  );
  expect(screen.queryByTestId("chosen-file")).not.toBeInTheDocument();
});

test("a site photo must be an image: a PDF waits with a hint", () => {
  setup([]);
  fireEvent.change(screen.getByLabelText("What is it?"), { target: { value: "__photo" } });
  fireEvent.change(screen.getByLabelText("Choose a file"), {
    target: { files: [new File(["x"], "plan.pdf", { type: "application/pdf" })] },
  });
  expect(screen.getByRole("button", { name: "Upload and read" })).toBeDisabled();
  expect(screen.getByText(/A site photo must be an image/)).toBeInTheDocument();
});
