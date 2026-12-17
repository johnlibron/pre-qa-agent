import { expect, type Page, test } from "@playwright/test";

async function openReport(page: Page, title: string) {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Reports" }).getByRole("button", { name: new RegExp(title) }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
}

async function analyse(page: Page) {
  await page.getByRole("button", { name: /^Analyse/ }).click();
  await expect(page.getByTestId("analysis-status")).toHaveText("Done");
}

test("a claim with problems: code, classifier and LLM findings, evidence and a reviewer mark", async ({ page }) => {
  await openReport(page, "Client visit to Chicago");
  await analyse(page);

  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  await expect(panel.getByTestId("finding-EXP-001")).toHaveAttribute("data-status", "flagged");
  await expect(panel.getByTestId("finding-EXP-007")).toContainText("Code + classifier");
  await expect(panel.getByTestId("finding-EXP-011")).toContainText("but the data on file says 3,120.00");

  await panel.getByTestId("finding-EXP-009").getByRole("button", { name: /Show on page 3/ }).click();
  await expect(page.locator("#page-3 mark")).toHaveText("My partner joined me for the weekend and I extended my stay to Monday.");

  await panel.getByRole("group", { name: "Mark EXP-012" }).getByRole("button", { name: "Wrong" }).click();
  await expect(panel.getByRole("group", { name: "Mark EXP-012" }).getByRole("button", { name: "Wrong" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await page.getByRole("link", { name: "Runs" }).click();
  await expect(page.getByRole("row", { name: /Client visit to Chicago/ })).toContainText("EXP-012 wrong");
});

test("a rule whose attachment is missing is listed as could not run", async ({ page }) => {
  await openReport(page, "Slip in the staff kitchen");
  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  await expect(panel.getByRole("heading", { name: /Checks that could not run/ })).toBeVisible();
  await expect(panel.getByTestId("finding-INC-010")).toContainText("Needs the witness_statements attachment");
  await expect(panel.getByRole("heading", { name: /Critical/ })).toContainText("(0)");
});

test("editing a report and checking it again clears the finding it fixed", async ({ page }) => {
  await openReport(page, "Client visit to Chicago");
  await page.getByRole("button", { name: "Edit report" }).click();
  const editor = page.getByRole("textbox", { name: "Report JSON" });
  const json = JSON.parse(await editor.inputValue());
  json.fields.approver = "Avery Chen";
  await editor.fill(JSON.stringify(json, null, 2));
  await page.getByRole("button", { name: "Save" }).click();

  await expect(page.getByRole("navigation", { name: "Reports" })).toContainText("edited");
  await analyse(page);
  await expect(page.getByTestId("finding-EXP-005")).toHaveAttribute("data-status", "passed");

  await page.getByRole("button", { name: "Edit report" }).click();
  await page.getByRole("button", { name: "Undo my changes" }).click();
  await expect(page.getByRole("navigation", { name: "Reports" })).not.toContainText("edited");
});

test("a report that breaks its schema can't be analysed until a reviewer overrides it with a reason", async ({ page }) => {
  await openReport(page, "Client visit to Chicago");
  await page.getByRole("button", { name: "Edit report" }).click();
  const editor = page.getByRole("textbox", { name: "Report JSON" });
  const json = JSON.parse(await editor.inputValue());
  delete json.fields.submitted;
  await editor.fill(JSON.stringify(json, null, 2));
  await page.getByRole("button", { name: "Save" }).click();

  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  const validation = panel.getByRole("region", { name: "Validation" });
  await expect(validation).toContainText("1 validation problem");
  await expect(validation).toContainText("fields.submitted is missing");
  await expect(panel.getByRole("button", { name: "Analyse" })).toBeDisabled();

  await validation.getByRole("button", { name: "Override" }).click();
  const form = validation.getByRole("form", { name: "Override validation" });
  await form.getByRole("textbox", { name: "Your name" }).fill("Sam Reviewer");
  await form.getByRole("textbox", { name: "Why analyse it anyway?" }).fill("The submitted date is on the paper form.");
  await form.getByRole("button", { name: "Override and analyse" }).click();
  await expect(panel.getByTestId("validation-override")).toContainText("overridden by Sam Reviewer");
  await expect(panel.getByTestId("finding-EXP-005")).toBeVisible();

  await page.getByRole("button", { name: "Edit report" }).click();
  await page.getByRole("button", { name: "Undo my changes" }).click();
  await expect(validation).toHaveCount(0);
  await expect(panel.getByRole("button", { name: /Analyse/ })).toBeEnabled();
});

test("the rules page filters by who decides", async ({ page }) => {
  await page.goto("/rules");
  await page.getByLabel("Decided by").selectOption("llm");
  await expect(page.getByTestId("rule-EXP-009")).toBeVisible();
  await expect(page.getByTestId("rule-EXP-001")).toHaveCount(0);
  await page.getByTestId("rule-EXP-011").locator("summary").first().click();
  await expect(page.getByTestId("rule-EXP-011")).toContainText("code compares it with $.fields.total_claimed");
});

test("a valuation that fails every check, with LLM rules marked as settled offline", async ({ page }) => {
  await openReport(page, "Valuation: Townhouse 4, 14 Wattle Grove, Riverbend");
  await analyse(page);

  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  // VAL-015 reads the photo date stamps: flagged where Tesseract is installed, "could not run" where it isn't.
  await expect(panel.locator('[data-testid^="finding-VAL-"]:not([data-testid="finding-VAL-015"])[data-status="flagged"]')).toHaveCount(14);
  await expect(panel.getByTestId("finding-VAL-015")).toHaveAttribute("data-status", /flagged|not_run/);
  await expect(panel.getByTestId("finding-VAL-001")).toContainText("Code");
  await expect(panel.getByTestId("finding-VAL-007")).toContainText("Code + classifier");
  await expect(panel.getByTestId("finding-VAL-012")).toContainText("985,000.00, but the data on file says 958,000.00");
  await expect(panel.getByTestId("finding-VAL-009")).toContainText("LLM rule · offline");
  await expect(page.getByTestId("report-client")).toHaveText("· for harbour-mutual");
  await expect(panel.getByTestId("finding-HM-001")).toHaveAttribute("data-status", "flagged");
  await expect(panel.getByTestId("finding-VAL-009")).not.toContainText("LLM judgement");
});

test("a report's scans and photos are listed with what was read, and an uploaded document feeds the checks", async ({ page }) => {
  await openReport(page, "Valuation: Townhouse 4, 14 Wattle Grove, Riverbend");
  const files = page.getByRole("region", { name: "Attachments and photos" });
  await expect(files.getByTestId("document-file")).toHaveCount(2);
  await expect(files.getByTestId("photo-file")).toHaveCount(3);
  await expect(files.getByRole("link", { name: "strata-report.pdf" })).toBeVisible();
  await expect(files.getByAltText("Garage wall, damp staining")).toBeVisible();

  await openReport(page, "Valuation: Unit 7, 22 Harbour Street, Northport");
  const sound = page.getByRole("region", { name: "Attachments and photos" });
  await expect(sound.getByTestId("needed-inputs")).toContainText("Strata report");
  await sound.getByLabel("What is it?").selectOption("strata_report");
  await sound.getByLabel("Choose a file").setInputFiles({
    name: "strata.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Strata report. A special levy of $9,000 per lot was raised in 2026 for roof works."),
  });
  await sound.getByRole("button", { name: "Upload and read" }).click();
  await expect(sound.getByRole("link", { name: "strata.txt" })).toBeVisible();

  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  await expect(panel.getByTestId("finding-VAL-011")).toHaveAttribute("data-status", "flagged");

  await sound.getByRole("button", { name: "Remove strata.txt" }).click();
  await expect(sound.getByRole("link", { name: "strata.txt" })).toHaveCount(0);
});

test("adding a rule: try it, save it as a draft, release it through the gate, and see it in the next analysis", async ({
  page,
}) => {
  await page.goto("/rules");
  await page.getByRole("button", { name: "New rule" }).click();
  const dialog = page.getByRole("dialog", { name: "New rule" });
  await dialog.getByLabel("Rule id").fill("ACME-001");
  await dialog.getByLabel("Title").fill("Claims over $3,000 name a second approver");
  await dialog.getByLabel("Card text when it flags").fill("A claim over $3,000 has no second approver.");
  await dialog.getByLabel("Expense claim").check();
  await dialog.getByLabel("Pack (folder)").fill("acme-policy");
  await dialog.getByLabel("When to flag").fill(
    JSON.stringify({ and: [{ gt: ["$.fields.total_claimed", 3000] }, { absent: "$.fields.second_approver" }] }),
  );

  await dialog.getByLabel("Report to try on").selectOption("EXP-1002");
  await dialog.getByRole("button", { name: "Try it" }).click();
  await expect(dialog.getByTestId("rule-trial")).toContainText("It would flag this report.");
  await expect(dialog.getByTestId("rule-trial")).toContainText("Nothing was saved.");

  await dialog.getByLabel("When to flag").fill("{\"bogus\": 1}");
  await dialog.getByRole("button", { name: "Save rule" }).click();
  await expect(dialog.getByRole("alert")).toContainText("unknown operator 'bogus'");
  await dialog.getByLabel("When to flag").fill(
    JSON.stringify({ and: [{ gt: ["$.fields.total_claimed", 3000] }, { absent: "$.fields.second_approver" }] }),
  );
  await dialog.getByRole("button", { name: "Save rule" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId("rule-ACME-001")).toContainText("yours");
  await expect(page.getByTestId("rule-ACME-001")).toContainText("added, not released");

  await openReport(page, "Client visit to Chicago");
  await analyse(page);
  await expect(page.getByTestId("finding-EXP-001")).toBeVisible();
  await expect(page.getByTestId("finding-ACME-001")).toHaveCount(0);

  await page.goto("/rules");
  const releases = page.getByRole("region", { name: "Rule releases" });
  await expect(releases.getByRole("list", { name: "Unreleased changes" })).toContainText("ACME-001");
  await releases.getByRole("textbox", { name: "Your name" }).fill("Sam Reviewer");
  await releases.getByRole("button", { name: "Publish release" }).click();
  await expect(releases.getByTestId("release-gate-result")).toHaveAttribute("data-passed", "true");
  await expect(releases).toContainText("Analysis uses release 2");
  await expect(page.getByTestId("rule-ACME-001")).not.toContainText("not released");

  await openReport(page, "Client visit to Chicago");
  await analyse(page);
  await expect(page.getByTestId("finding-ACME-001")).toHaveAttribute("data-status", "flagged");

  await page.goto("/rules");
  await page.getByTestId("rule-ACME-001").locator("summary").first().click();
  await page.getByTestId("rule-ACME-001").getByRole("button", { name: "Delete" }).click();
  await expect(page.getByTestId("rule-ACME-001")).toContainText("deleted, not released");
  await releases.getByRole("button", { name: "Discard changes" }).click();
  await expect(page.getByTestId("rule-ACME-001")).not.toContainText("not released");

  await releases.getByText(/History/).click();
  await releases.getByTestId("release-1").getByRole("button", { name: "Roll back to this" }).click();
  await expect(releases).toContainText("Analysis uses release 3");
  await expect(page.getByTestId("rule-ACME-001")).toHaveCount(0);
});

test("compiling a rule from its text needs a model, and says so", async ({ page }) => {
  await page.goto("/rules");
  await page.getByRole("button", { name: "New rule" }).click();
  const dialog = page.getByRole("dialog", { name: "New rule" });
  await dialog.getByLabel("Title").fill("Recent sales");
  await dialog.getByLabel("Property valuation").check();
  await dialog.getByLabel("Rule body").fill("Flag the valuation when fewer than four comparable sales are listed.");
  await dialog.getByRole("button", { name: "Compile from the text" }).click();
  await expect(dialog.getByRole("alert")).toContainText("The rule compiler needs a model");
});

test("critical findings block the release until each is overridden with a reason", async ({ page }) => {
  await openReport(page, "Forklift collision in Warehouse 3");
  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  const gate = panel.getByRole("region", { name: "Release gate" });
  await expect(gate).toHaveAttribute("data-state", "blocked");
  await expect(gate).toContainText("Blocked: 4 critical findings to fix or override.");
  await gate.getByRole("textbox", { name: "Your name" }).fill("Sam Reviewer");
  await expect(gate.getByRole("button", { name: "Release" })).toBeDisabled();

  for (const ruleId of ["INC-001", "INC-003", "INC-006", "INC-008"]) {
    const card = panel.getByTestId(`finding-${ruleId}`);
    await card.getByRole("button", { name: "Override" }).click();
    await card
      .getByRole("textbox", { name: /safe to release anyway/ })
      .fill("Checked with the site manager; recorded on file.");
    await card.getByRole("button", { name: "Save override" }).click();
    await expect(card.getByTestId(`override-${ruleId}`)).toContainText("Overridden by Sam Reviewer");
    await expect(card).toHaveAttribute("data-overridden", "true");
  }
  await expect(gate).toHaveAttribute("data-state", "ready");
  await expect(panel.getByRole("heading", { name: /Critical/ })).toContainText("0 open, 4 overridden");
  await gate.getByRole("button", { name: "Release" }).click();
  await expect(gate).toHaveAttribute("data-state", "released");
  await expect(gate).toContainText("Released by Sam Reviewer");
  await expect(panel.getByRole("button", { name: "Override" })).toHaveCount(0);

  await page.getByRole("link", { name: "Runs" }).click();
  await expect(page.getByRole("row", { name: /Forklift collision/ })).toContainText(
    "Released by Sam Reviewer · 4 overrides",
  );
});

test("override all clears the open critical findings at once, keeping one done on its own", async ({ page }) => {
  await openReport(page, "Client visit to Chicago");
  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  const gate = panel.getByRole("region", { name: "Release gate" });
  await expect(gate).toHaveAttribute("data-state", "blocked");
  await gate.getByRole("textbox", { name: "Your name" }).fill("Sam Reviewer");
  const first = panel.locator("[data-testid^='finding-']", { has: page.getByRole("button", { name: "Override" }) }).first();
  const firstId = (await first.getAttribute("data-testid"))!.replace("finding-", "");
  await first.getByRole("button", { name: "Override" }).click();
  await first.getByRole("textbox", { name: /safe to release anyway/ }).fill("Checked this one with the approver.");
  await first.getByRole("button", { name: "Save override" }).click();
  await expect(first.getByTestId(`override-${firstId}`)).toBeVisible();

  await gate.getByRole("button", { name: /^Override all \(\d+\)$/ }).click();
  const form = gate.getByRole("form", { name: "Override all" });
  await expect(form).not.toContainText(firstId);
  await form
    .getByRole("textbox", { name: /safe to release with all/ })
    .fill("Reviewed with the approver; all on file.");
  await form.getByRole("button", { name: /^Override all \d+$/ }).click();
  await expect(gate).toHaveAttribute("data-state", "ready");
  await expect(panel.getByTestId(`override-${firstId}`)).toContainText("Checked this one");
  await expect(panel.locator("[data-testid^='override-']").last()).toContainText("all on file");
});

test("switches: Pre-QA rolled out to expense claims first, and overrides turned off", async ({ page }) => {
  async function setSwitch(name: string, scope: "Off" | "Every report" | "Only these report types", types: string[] = []) {
    await page.goto("/switches");
    await page.getByRole("textbox", { name: "Your name" }).fill("Sam Admin");
    const row = page.getByTestId(`switch-${name}`);
    await row.getByRole("radio", { name: scope }).check();
    for (const t of types) await row.getByRole("checkbox", { name: t }).check();
    await row.getByRole("button", { name: "Save" }).click();
    await expect(page.getByTestId(`switch-${name}`)).toContainText("changed by Sam Admin");
  }

  await setSwitch("pre_qa", "Only these report types", ["Expense claim"]);
  await openReport(page, "Forklift collision in Warehouse 3");
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  await expect(panel.getByTestId("pre-qa-off")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Analyse" })).toBeDisabled();
  await openReport(page, "Client visit to Chicago");
  await expect(panel.getByRole("button", { name: /Analyse/ })).toBeEnabled();

  await setSwitch("pre_qa", "Every report");
  await setSwitch("release_override", "Off");
  await openReport(page, "Valuation: Townhouse 4, 14 Wattle Grove, Riverbend");
  await analyse(page);
  await expect(panel.getByRole("region", { name: "Release gate" })).toHaveAttribute("data-state", "blocked");
  await expect(panel.getByTestId("finding-VAL-001").getByRole("button", { name: "Override" })).toHaveCount(0);

  await setSwitch("release_override", "Every report");
  await openReport(page, "Valuation: Townhouse 4, 14 Wattle Grove, Riverbend");
  await analyse(page);
  await expect(panel.getByTestId("finding-VAL-001").getByRole("button", { name: "Override" })).toBeVisible();
});

test("Fix this edits a finding's page and analyses the report again", async ({ page }) => {
  await openReport(page, "Conference trip to Denver");
  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  const card = panel.locator("[data-testid^='finding-'][data-status='flagged']").first();
  const testId = (await card.getAttribute("data-testid"))!;
  await card.getByRole("button", { name: "Fix this" }).click();
  const dialog = page.getByRole("dialog", { name: /^Fix / });
  await expect(dialog.getByTestId("fix-problem")).toBeVisible();
  const text = dialog.getByRole("textbox", { name: /^Text of / });
  await text.fill(`${await text.inputValue()} Checked by the approver.`);
  const reanalysed = page.waitForRequest((r) => r.url().endsWith("/evaluations/quick") && r.method() === "POST");
  await dialog.getByRole("button", { name: "Save and analyse again" }).click();
  await reanalysed; // a new analysis, not the "Done" left from the first one
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId("analysis-status")).toHaveText("Done");
  await expect(page.getByRole("region", { name: "Report" })).toContainText("Checked by the approver.");
  // the note agrees with the card: listed as fixed if it passes now, counted as still flagged if not
  const changes = panel.getByTestId("changes");
  await expect(changes).toContainText("Since the last check");
  const ruleId = testId.replace("finding-", "");
  const fixedLine = changes.locator("p", { hasText: "Fixed:" });
  const status = await panel.getByTestId(testId).getAttribute("data-status");
  if (status === "passed") await expect(fixedLine).toContainText(ruleId);
  else await expect(fixedLine).not.toContainText(ruleId);
  if (status === "flagged") await expect(changes).toContainText(/Still flagged: [1-9]/);
  if (status === "not_run") await expect(changes.locator("p", { hasText: "Couldn't check again" })).toContainText(ruleId);
});

test("a batch the model doesn't answer can be retried on its own", async ({ page }) => {
  let batches = 0;
  await page.route("**/evaluations", async (route) => {
    batches += 1;
    if (batches === 2) {
      await route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"The model\'s quota is spent."}' });
    } else {
      await route.continue();
    }
  });
  await openReport(page, "Client visit to Chicago");
  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  const note = panel.getByTestId("retry-rest");
  await expect(note).toContainText("could not be checked");
  await expect(note).toContainText("The model's quota is spent.");

  const retried = page.waitForRequest((r) => r.url().endsWith("/evaluations") && r.method() === "POST");
  await note.getByRole("button", { name: "Retry the rest" }).click();
  await retried;
  await expect(page.getByTestId("analysis-status")).toHaveText("Done");
  await expect(note).toHaveCount(0);
  await expect(panel.getByTestId("finding-EXP-009")).not.toHaveAttribute("data-status", "not_run");
});

test("when the API can't be reached, the code checks run in the browser and give the server's answers", async ({ page }) => {
  await openReport(page, "Client visit to Chicago");
  await analyse(page);
  const panel = page.getByRole("complementary", { name: "Pre-QA review" });
  const codeRules = ["EXP-001", "EXP-002", "EXP-003", "EXP-004", "EXP-005", "EXP-006"];
  const online: string[] = [];
  for (const id of codeRules) online.push((await panel.getByTestId(`finding-${id}`).getAttribute("data-status"))!);

  await page.route("**/evaluations/**", (route) => route.abort("internetdisconnected"));
  await page.getByRole("button", { name: /^Analyse/ }).click();
  await expect(page.getByTestId("analysis-status")).toHaveText("Checked in this browser");
  await expect(panel.getByTestId("offline-note")).toContainText("ran in this browser");
  for (const [i, id] of codeRules.entries()) {
    await expect(panel.getByTestId(`finding-${id}`)).toHaveAttribute("data-status", online[i]);
  }
  await expect(panel.getByTestId("finding-EXP-009")).toHaveCount(0); // a model check needs the API
});
