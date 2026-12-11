import { render, screen } from "@testing-library/react";
import { RuleBody } from "./RuleBody";

test("renders bullets, bold and code", () => {
  render(<RuleBody body={"Intro line.\n* **Trigger:** a `lines` total\n* second"} />);
  expect(screen.getByText("Intro line.")).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText("Trigger:").tagName).toBe("STRONG");
  expect(screen.getByText("lines").tagName).toBe("CODE");
});
