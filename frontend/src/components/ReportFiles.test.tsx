import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Api, FileInfo, ReportDetail } from "@/lib/api";
import { ReportFiles } from "./ReportFiles";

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

const detail = (files: FileInfo[]): ReportDetail => ({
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
  inputs: [],
  files,
});

function setup(files: FileInfo[], client: Partial<Api> = {}) {
  const api = {
    fileUrl: (r: string, f: string) => `http://api/${r}/${f}`,
    ...client,
  } as Api;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ReportFiles detail={detail(files)} client={api} />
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
