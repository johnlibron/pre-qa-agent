import { highlight } from "./highlight";

test("marks the quote, ignoring case and extra whitespace", () => {
  expect(highlight("My partner joined me for\nthe weekend. Other text.", "my partner joined me for the weekend.")).toEqual([
    { text: "My partner joined me for\nthe weekend.", mark: true },
    { text: " Other text.", mark: false },
  ]);
});

test("leaves the text alone when the quote isn't there", () => {
  expect(highlight("Body", "missing")).toEqual([{ text: "Body", mark: false }]);
  expect(highlight("Body", "")).toEqual([{ text: "Body", mark: false }]);
});

test("escapes regex characters in the quote", () => {
  expect(highlight("Paid $1.50 (cash)", "$1.50 (cash)")[1]).toEqual({ text: "$1.50 (cash)", mark: true });
});
