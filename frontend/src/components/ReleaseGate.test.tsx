import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Gate } from "@/lib/api";
import { finding } from "@/test/fixtures";
import { FindingCard } from "./FindingCard";
import { ReleaseGate } from "./ReleaseGate";

const gate = (over: Partial<Gate> = {}): Gate => ({
  run_id: "run-1",
  report_id: "EXP-1002",
  state: "blocked",
  reason: "",
  blockers: [
    {
      rule_id: "EXP-001",
      title: "t",
      message: "m",
      status: "flagged",
      override: null,
    },
  ],
  open: 1,
  released: null,
  override_min_reason: 20,
  can_override: true,
  ...over,
});

test("a blocked gate says how many findings hold it and won't release", () => {
  render(<ReleaseGate gate={gate()} reviewer="Sam Reviewer" onReviewer={jest.fn()} onRelease={jest.fn()} />);
  expect(screen.getByText("Blocked: 1 critical finding to fix or override.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Release" })).toBeDisabled();
});

test("a ready gate releases once a name is given, and shows the API's refusal", async () => {
  const onRelease = jest.fn().mockRejectedValue(new Error("A newer analysis of this report exists."));
  const { rerender } = render(
    <ReleaseGate gate={gate({ state: "ready", open: 0 })} reviewer="" onReviewer={jest.fn()} onRelease={onRelease} />,
  );
  expect(screen.getByRole("button", { name: "Release" })).toBeDisabled();
  rerender(
    <ReleaseGate
      gate={gate({ state: "ready", open: 0 })}
      reviewer="Sam"
      onReviewer={jest.fn()}
      onRelease={onRelease}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Release" }));
  expect(onRelease).toHaveBeenCalled();
  expect(await screen.findByRole("alert")).toHaveTextContent("A newer analysis");
});

test("released and stale gates take no more changes", () => {
  const { rerender } = render(
    <ReleaseGate
      gate={gate({
        state: "released",
        released: { by: "Sam", released_at: "2026-12-16T01:00:00Z" },
      })}
      reviewer="Sam"
      onReviewer={jest.fn()}
      onRelease={jest.fn()}
    />,
  );
  expect(screen.getByText("Released by Sam")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Release" })).not.toBeInTheDocument();
  rerender(
    <ReleaseGate
      gate={gate({
        state: "stale",
        reason: "The report changed after this run. Analyse again.",
      })}
      reviewer="Sam"
      onReviewer={jest.fn()}
      onRelease={jest.fn()}
    />,
  );
  expect(screen.getByText(/The report changed after this run/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Release" })).not.toBeInTheDocument();
});

test("a blocking finding is overridden with a reason long enough, signed by the reviewer", async () => {
  const onSave = jest.fn().mockResolvedValue(undefined);
  const props = {
    current: null,
    open: true,
    reviewer: "Sam Reviewer",
    minReason: 20,
    onSave,
    onWithdraw: jest.fn(),
  };
  render(<FindingCard finding={finding({ severity: "critical" })} override={props} />);
  await userEvent.click(screen.getByRole("button", { name: "Override" }));
  const save = screen.getByRole("button", { name: "Save override" });
  await userEvent.type(screen.getByRole("textbox", { name: /safe to release anyway/ }), "too short");
  expect(save).toBeDisabled();
  await userEvent.type(screen.getByRole("textbox"), ", but the manager signed it off");
  expect(screen.getByText("Signed as Sam Reviewer.")).toBeInTheDocument();
  await userEvent.click(save);
  expect(onSave).toHaveBeenCalledWith("too short, but the manager signed it off");
});

test("an override shows who made it and can be withdrawn while the gate is open", async () => {
  const onWithdraw = jest.fn().mockResolvedValue(undefined);
  const current = {
    rule_id: "EXP-001",
    by: "Sam",
    reason: "Signed off by phone.",
    created_at: "2026-12-16T01:00:00Z",
  };
  const props = {
    current,
    open: true,
    reviewer: "Sam",
    minReason: 20,
    onSave: jest.fn(),
    onWithdraw,
  };
  const { rerender } = render(<FindingCard finding={finding()} override={props} />);
  expect(screen.getByText(/Overridden by Sam:/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Withdraw override" }));
  expect(onWithdraw).toHaveBeenCalled();
  rerender(<FindingCard finding={finding()} override={{ ...props, open: false }} />);
  expect(screen.queryByRole("button", { name: "Withdraw override" })).not.toBeInTheDocument();
});

test("an overridden finding is greyed out with an Overridden badge", () => {
  const current = { rule_id: "EXP-001", by: "Sam", reason: "Signed off by phone.", created_at: "2026-12-16T01:00:00Z" };
  const props = { current: null, open: true, reviewer: "Sam", minReason: 20, onSave: jest.fn(), onWithdraw: jest.fn() };
  const { rerender } = render(<FindingCard finding={finding({ severity: "critical" })} override={props} />);
  expect(screen.queryByText("Overridden")).not.toBeInTheDocument();
  expect(screen.getByTestId("finding-EXP-001")).not.toHaveAttribute("data-overridden");
  rerender(<FindingCard finding={finding({ severity: "critical" })} override={{ ...props, current }} />);
  expect(screen.getByText("Overridden")).toBeInTheDocument();
  expect(screen.getByTestId("finding-EXP-001")).toHaveAttribute("data-overridden", "true");
  expect(screen.getByTestId("finding-EXP-001")).toHaveClass("bg-slate-50");
  rerender(<FindingCard finding={finding({ severity: "critical" })} override={props} />);
  expect(screen.queryByText("Overridden")).not.toBeInTheDocument();
  expect(screen.getByTestId("finding-EXP-001")).not.toHaveAttribute("data-overridden");
  expect(screen.getByTestId("finding-EXP-001")).not.toHaveClass("bg-slate-50");
});

const two = gate({
  open: 2,
  blockers: [
    { rule_id: "EXP-001", title: "t", message: "m", status: "flagged", override: null },
    { rule_id: "EXP-004", title: "t", message: "m", status: "not_run", override: null },
  ],
});

test("override all lists what it covers and saves one reason for every open finding", async () => {
  const onOverrideAll = jest.fn().mockResolvedValue(undefined);
  render(
    <ReleaseGate
      gate={two}
      reviewer="Sam Reviewer"
      onReviewer={jest.fn()}
      onRelease={jest.fn()}
      onOverrideAll={onOverrideAll}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Override all (2)" }));
  const form = screen.getByRole("form", { name: "Override all" });
  expect(form).toHaveTextContent("EXP-001, EXP-004");
  const save = screen.getByRole("button", { name: "Override all 2" });
  await userEvent.type(screen.getByLabelText(/Why is it safe/), "short");
  expect(save).toBeDisabled();
  await userEvent.type(screen.getByLabelText(/Why is it safe/), " — both confirmed with the client today.");
  await userEvent.click(save);
  expect(onOverrideAll).toHaveBeenCalledWith("short — both confirmed with the client today.", ["EXP-001", "EXP-004"]);
});

test("override all is offered only with two or more open findings and overrides allowed, enabled only with a name", () => {
  const props = { reviewer: "Sam Reviewer", onReviewer: jest.fn(), onRelease: jest.fn(), onOverrideAll: jest.fn() };
  const { rerender } = render(<ReleaseGate gate={gate()} {...props} />);
  expect(screen.queryByRole("button", { name: /Override all/ })).not.toBeInTheDocument();
  rerender(<ReleaseGate gate={{ ...two, can_override: false }} {...props} />);
  expect(screen.queryByRole("button", { name: /Override all/ })).not.toBeInTheDocument();
  rerender(<ReleaseGate gate={two} {...props} reviewer="" />);
  expect(screen.getByRole("button", { name: "Override all (2)" })).toBeDisabled();
});

test("override all starts afresh when it goes away and comes back, or is cancelled", async () => {
  const props = { reviewer: "Sam Reviewer", onReviewer: jest.fn(), onRelease: jest.fn(), onOverrideAll: jest.fn() };
  const { rerender } = render(<ReleaseGate gate={two} {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Override all (2)" }));
  await userEvent.type(screen.getByLabelText(/Why is it safe/), "An old reason for an old list.");
  rerender(<ReleaseGate gate={{ ...two, open: 1, blockers: two.blockers.slice(0, 1) }} {...props} />);
  rerender(<ReleaseGate gate={two} {...props} />);
  expect(screen.queryByRole("form", { name: "Override all" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Override all (2)" }));
  expect(screen.getByLabelText(/Why is it safe/)).toHaveValue("");
  await userEvent.type(screen.getByLabelText(/Why is it safe/), "Typed, then thought better of it.");
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await userEvent.click(screen.getByRole("button", { name: "Override all (2)" }));
  expect(screen.getByLabelText(/Why is it safe/)).toHaveValue("");
});

test("override all sends the findings the form showed, even if more open while it is filled in", async () => {
  const onOverrideAll = jest.fn().mockResolvedValue(undefined);
  const props = { reviewer: "Sam Reviewer", onReviewer: jest.fn(), onRelease: jest.fn(), onOverrideAll };
  const { rerender } = render(<ReleaseGate gate={two} {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Override all (2)" }));
  await userEvent.type(screen.getByLabelText(/Why is it safe/), "Both confirmed with the client today.");
  const third = { rule_id: "EXP-011", title: "t", message: "m", status: "flagged" as const, override: null };
  rerender(<ReleaseGate gate={{ ...two, open: 3, blockers: [...two.blockers, third] }} {...props} />);
  expect(screen.getByRole("form", { name: "Override all" })).toHaveTextContent("EXP-001, EXP-004");
  expect(screen.getByRole("form", { name: "Override all" })).not.toHaveTextContent("EXP-011");
  await userEvent.click(screen.getByRole("button", { name: "Override all 2" }));
  expect(onOverrideAll).toHaveBeenCalledWith("Both confirmed with the client today.", ["EXP-001", "EXP-004"]);
});

test("a refused override all goes back to the button with the reason kept, so the new list can be looked at", async () => {
  const onOverrideAll = jest.fn().mockRejectedValueOnce(new Error("The open findings changed since you looked."));
  const props = { reviewer: "Sam Reviewer", onReviewer: jest.fn(), onRelease: jest.fn(), onOverrideAll };
  const third = { rule_id: "EXP-011", title: "t", message: "m", status: "flagged" as const, override: null };
  const { rerender } = render(
    <ReleaseGate gate={{ ...two, open: 3, blockers: [...two.blockers, third] }} {...props} />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Override all (3)" }));
  await userEvent.type(screen.getByLabelText(/Why is it safe/), "All confirmed with the client today.");
  rerender(<ReleaseGate gate={two} {...props} />); // EXP-011 overridden on its own meanwhile
  await userEvent.click(screen.getByRole("button", { name: "Override all 3" }));
  expect(screen.getByRole("alert")).toHaveTextContent("changed since you looked");
  expect(screen.queryByRole("form", { name: "Override all" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Override all (2)" }));
  expect(screen.getByRole("form", { name: "Override all" })).toHaveTextContent("EXP-001, EXP-004");
  expect(screen.getByLabelText(/Why is it safe/)).toHaveValue("All confirmed with the client today.");
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("without a name the gate says why Release and Override all wait", () => {
  const props = { onReviewer: jest.fn(), onRelease: jest.fn(), onOverrideAll: jest.fn() };
  const { rerender } = render(<ReleaseGate gate={two} reviewer="" {...props} />);
  expect(screen.getByTestId("name-hint")).toHaveTextContent("Type your name first");
  rerender(<ReleaseGate gate={two} reviewer="Sam Reviewer" {...props} />);
  expect(screen.queryByTestId("name-hint")).not.toBeInTheDocument();
});

test("a critical check that could not run is named as such in the gate, not as a finding", () => {
  const props = { reviewer: "Sam Reviewer", onReviewer: jest.fn(), onRelease: jest.fn() };
  const { rerender } = render(<ReleaseGate gate={{ ...two, open: 1, blockers: two.blockers.slice(1) }} {...props} />);
  expect(
    screen.getByText("Blocked: 1 critical check couldn't run. See the card for why, or override."),
  ).toBeInTheDocument();
  rerender(<ReleaseGate gate={two} {...props} />);
  expect(
    screen.getByText("Blocked: 1 critical finding and 1 critical check that couldn't run, to fix or override."),
  ).toBeInTheDocument();
});

test("the headline for a check that couldn't run doesn't promise an attachment will fix it", () => {
  const props = { reviewer: "Sam Reviewer", onReviewer: jest.fn(), onRelease: jest.fn() };
  render(<ReleaseGate gate={{ ...two, open: 1, blockers: two.blockers.slice(1) }} {...props} />);
  expect(screen.getByTestId("release-gate")).not.toHaveTextContent("Add what it needs");
  expect(screen.getByTestId("release-gate")).toHaveTextContent("See the card for why");
});
