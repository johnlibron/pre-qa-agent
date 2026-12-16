import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Validation } from "@/lib/api";
import { ValidationGate } from "./ValidationGate";

const validation = (over: Partial<Validation> = {}): Validation => ({
  report_id: "EXP-1002",
  valid: false,
  problems: [
    { path: "fields.submitted", message: "is missing" },
    { path: "sections.declaration", message: "is empty" },
  ],
  can_override: true,
  override_min_reason: 20,
  ...over,
});

test("lists each problem with where it is", () => {
  render(
    <ValidationGate validation={validation()} reviewer="" onReviewer={jest.fn()} onOverride={jest.fn()} busy={false} />,
  );
  expect(screen.getByText("2 validation problems: fix the report before it is analysed")).toBeInTheDocument();
  expect(screen.getByText("fields.submitted")).toBeInTheDocument();
});

test("the override needs a name and a long enough reason, then analyses with them", async () => {
  const onOverride = jest.fn();
  render(
    <ValidationGate
      validation={validation()}
      reviewer="Sam Reviewer"
      onReviewer={jest.fn()}
      onOverride={onOverride}
      busy={false}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Override" }));
  const submit = screen.getByRole("button", { name: "Override and analyse" });
  await userEvent.type(screen.getByRole("textbox", { name: "Why analyse it anyway?" }), "too short");
  expect(submit).toBeDisabled();
  await userEvent.type(screen.getByRole("textbox", { name: "Why analyse it anyway?" }), " but now it is long enough");
  await userEvent.click(submit);
  expect(onOverride).toHaveBeenCalledWith({ by: "Sam Reviewer", reason: "too short but now it is long enough" });
});

test("no override button when overriding is switched off", () => {
  render(
    <ValidationGate
      validation={validation({ can_override: false })}
      reviewer=""
      onReviewer={jest.fn()}
      onOverride={jest.fn()}
      busy={false}
    />,
  );
  expect(screen.queryByRole("button", { name: "Override" })).not.toBeInTheDocument();
});
