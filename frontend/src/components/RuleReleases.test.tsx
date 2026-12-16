import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReleaseGateResult, RuleRelease } from "@/lib/api";
import { RuleReleases } from "./RuleReleases";

const release = (over: Partial<RuleRelease> = {}): RuleRelease => ({
  id: 1,
  created_at: "2026-12-01T09:00:00Z",
  by: "start-up",
  note: "",
  kind: "initial",
  rules: 0,
  changes: [],
  gate: null,
  ...over,
});

const refused: ReleaseGateResult = {
  passed: false,
  checks: [
    { name: "Every rule loads", passed: true, details: [], notes: ["40 rules"] },
    {
      name: "Code and classifier rules catch no fewer",
      passed: false,
      details: ["ACME-001 no longer flags EXP-1002"],
      notes: [],
    },
  ],
};

const props = (over: Partial<Parameters<typeof RuleReleases>[0]> = {}) => ({
  live: 1,
  pending: [],
  releases: [release()],
  reviewer: "Sam Reviewer",
  onReviewer: jest.fn(),
  onCheck: jest.fn(),
  onPublish: jest.fn(),
  onRollBack: jest.fn(),
  onDiscard: jest.fn(),
  ...over,
});

test("with no edits it says so and offers no publish", () => {
  render(<RuleReleases {...props()} />);
  expect(screen.getByText(/No unreleased changes/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Publish release" })).not.toBeInTheDocument();
});

test("a refused release lists the failing check and its reason", async () => {
  const onPublish = jest.fn().mockResolvedValue({ release: null, gate: refused });
  render(
    <RuleReleases
      {...props({ pending: [{ rule_id: "ACME-001", kind: "changed", title: "Second approver" }], onPublish })}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Publish release" }));
  expect(onPublish).toHaveBeenCalledWith("");
  const result = await screen.findByTestId("release-gate-result");
  expect(result).toHaveAttribute("data-passed", "false");
  expect(result).toHaveTextContent("The gate refused this release. Nothing changed.");
  expect(result).toHaveTextContent("ACME-001 no longer flags EXP-1002");
});

test("publish needs a name, and roll back waits until the edits are released or discarded", () => {
  render(
    <RuleReleases
      {...props({
        reviewer: "",
        live: 2,
        pending: [{ rule_id: "ACME-002", kind: "added", title: "t" }],
        releases: [release({ id: 2, kind: "publish", by: "Sam" }), release()],
      })}
    />,
  );
  expect(screen.getByRole("button", { name: "Publish release" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Roll back to this" })).toBeDisabled();
});

test("an earlier release can be rolled back to", async () => {
  const onRollBack = jest.fn().mockResolvedValue(undefined);
  render(
    <RuleReleases {...props({ live: 2, releases: [release({ id: 2, kind: "publish" }), release()], onRollBack })} />,
  );
  expect(screen.getByTestId("release-2")).toHaveTextContent("live");
  await userEvent.click(screen.getByRole("button", { name: "Roll back to this" }));
  expect(onRollBack).toHaveBeenCalledWith(1);
});

test("a gate result goes away once the edits it checked change", async () => {
  const onCheck = jest.fn().mockResolvedValue({ passed: true, checks: [] });
  const first = [{ rule_id: "ACME-001", kind: "changed" as const, title: "Second approver" }];
  const { rerender } = render(<RuleReleases {...props({ pending: first, onCheck })} />);
  await userEvent.click(screen.getByRole("button", { name: "Check" }));
  expect(await screen.findByTestId("release-gate-result")).toHaveAttribute("data-passed", "true");
  rerender(<RuleReleases {...props({ pending: first, onCheck })} />);
  expect(screen.getByTestId("release-gate-result")).toBeInTheDocument();
  rerender(
    <RuleReleases {...props({ pending: [...first, { rule_id: "ACME-002", kind: "added", title: "x" }], onCheck })} />,
  );
  expect(screen.queryByTestId("release-gate-result")).not.toBeInTheDocument();
});
