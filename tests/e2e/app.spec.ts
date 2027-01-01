import { expect, test, type Page } from "@playwright/test";
import { existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";

const home = join(process.env.INTENTOS_E2E_DIR!, "Nikhil");
const shots = process.env.INTENTOS_SHOTS;
const shot = async (page: Page, name: string, fullPage = false) => { if (shots) { mkdirSync(shots, { recursive: true }); await page.waitForTimeout(350); await page.screenshot({ path: join(shots, `${name}.png`), fullPage }); } };
const ask = async (page: Page, text: string) => { await page.goto("/#/command"); await page.getByRole("textbox", { name: "Instruction" }).fill(text); await page.getByRole("button", { name: "Plan this" }).click(); await expect(page.getByRole("article")).toBeVisible(); };
const state = (page: Page, text: string | RegExp) => expect(page.getByRole("article").getByRole("status").first()).toContainText(text);


test.beforeEach(async ({ page }) => { page.on("pageerror", (e) => { throw e; }); });

test("first start asks for folders and AI", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Say it once");
  await shot(page, "01-onboarding");
  await page.getByLabel("Your name").fill("Nikhil");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Downloads" }).click();
  await expect(page.getByLabel("Access to Downloads")).toHaveValue("write");
  await shot(page, "02-onboarding-folders");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Start using IntentOS" }).click();
  await expect(page.getByRole("textbox", { name: "Instruction" })).toBeFocused();
  await shot(page, "03-command");
});

test("organizes files after approval, then undoes it", async ({ page }) => {
  await ask(page, "Organize my Downloads folder by file type");
  await state(page, "Needs you");
  await expect(page.getByText("lecture.mp4")).toBeVisible();
  expect(existsSync(join(home, "Downloads/Videos"))).toBe(false);
  await shot(page, "04-plan");
  await page.getByRole("button", { name: "Approve and run" }).click();
  await state(page, "Done");
  expect(existsSync(join(home, "Downloads/Videos/lecture.mp4"))).toBe(true);
  await shot(page, "05-done");
  await page.getByRole("button", { name: "Undo file changes" }).click();
  await expect(page.getByText(/changes undone/)).toBeVisible();
  expect(existsSync(join(home, "Downloads/lecture.mp4"))).toBe(true);
});

test("removal needs permission and a separate confirmation", async ({ page }) => {
  await ask(page, "Delete all .tmp files in Downloads");
  await expect(page.getByText("This needs your permission first")).toBeVisible();
  await shot(page, "06-permission");
  await page.getByRole("button", { name: "Allow removing from Downloads" }).click();
  const run = page.getByRole("button", { name: "Approve and run" });
  await expect(run).toBeDisabled();
  await page.getByRole("checkbox").check();
  await shot(page, "07-confirm");
  await run.click();
  await state(page, "Done");
  expect(existsSync(join(home, "Downloads/cache.tmp"))).toBe(false);
});

test("summarizes documents with sources", async ({ page }) => {
  await page.goto("/#/permissions");
  page.once("dialog", (d) => void d.accept(join(home, "Documents")));
  await page.getByRole("button", { name: "Add a folder" }).click();
  await expect(page.getByLabel("Access to Documents", { exact: true })).toBeVisible();
  await ask(page, "Summarize the PDFs about irrigation in Documents");
  await state(page, "Done");
  await expect(page.getByText("Source passages")).toBeVisible();
  await shot(page, "08-summary", true);
});

test("says plainly what it cannot do", async ({ page }) => {
  await ask(page, "book me a flight to Delhi");
  await expect(page.getByText(/nothing was done/)).toBeVisible();
  await page.getByRole("button", { name: "AI settings", exact: true }).last().click();
  await expect(page.getByRole("radio", { name: /Groq/ })).toBeVisible();
  await shot(page, "09-ai", true);
});

test("indexes and searches documents", async ({ page }) => {
  await page.goto("/#/documents");
  await page.getByRole("button", { name: "Index Documents" }).click();
  await state(page, "Done");
  await page.goto("/#/documents");
  await page.getByLabel("Search documents").fill("soil sensor calibration");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("irrigation notes.pdf").first()).toBeVisible();
  await shot(page, "10-documents", true);
});

test("adds a template, edits it on the canvas, saves a version and runs it", async ({ page }) => {
  await page.goto("/#/templates");
  await shot(page, "11-templates", true);
  await page.getByRole("listitem").filter({ hasText: "Clear duplicate files" }).getByRole("button", { name: "Use template" }).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(5);
  await expect(page.locator(".react-flow__edge")).toHaveCount(4);
  await page.getByText("Find duplicates").click();
  await page.getByLabel("Step name").fill("Look for duplicates");
  await shot(page, "12-workflow");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Version 2")).toBeVisible();
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Run" }).click();
  await state(page, "Needs you");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /Approve/ }).click();
  await state(page, "Done");
  await expect(page.locator('li[data-status="SKIPPED"]')).toHaveCount(1);
  await shot(page, "13-timeline", true);
});

test("builds a workflow from nothing", async ({ page }) => {
  await page.goto("/#/workflows/new");
  await page.getByRole("button", { name: "Add a step" }).click();
  await page.getByRole("button", { name: /^Create a note/ }).click();
  await page.getByLabel("Title").fill("From the canvas");
  await page.getByLabel("Workflow name").fill("Quick note");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Version 1")).toBeVisible();
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await page.getByRole("button", { name: "Approve and run" }).click();
  await state(page, "Done");
});

test("schedules a workflow and shows reminders", async ({ page }) => {
  await ask(page, "Remind me to follow up on internship applications tomorrow at 9am");
  await page.getByRole("button", { name: "Approve and run" }).click();
  await state(page, "Done");
  await page.goto("/#/schedules");
  await page.getByRole("button", { name: "New schedule" }).click();
  await page.getByLabel("Repeat").selectOption("week");
  await page.getByRole("checkbox").check();
  await shot(page, "14-new-schedule");
  await page.getByRole("button", { name: "Add schedule" }).click();
  await expect(page.getByText(/Every Monday at 09:00/)).toBeVisible();
  await expect(page.getByText("Follow up on internship applications")).toBeVisible();
  await shot(page, "15-schedules", true);
});

test("remaining screens load", async ({ page }) => {
  for (const [hash, title] of [["permissions", "Permissions"], ["integrations", "Integrations"], ["audit", "Audit history"], ["diagnostics", "Diagnostics"], ["workflows", "Workflows"]]) {
    await page.goto(`/#/${hash}`);
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await shot(page, `16-${hash}`, hash !== "audit");
  }
  await page.goto("/#/audit");
  await expect(page.getByText(/entries are intact/)).toBeVisible();
});

test("emergency stop blocks work until resumed", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Emergency stop" }).click();
  await expect(page.getByText(/Emergency stop is active/).first()).toBeVisible();
  await page.getByRole("textbox", { name: "Instruction" }).fill("list my notes");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Resume IntentOS first/)).toBeVisible();
  await page.getByRole("button", { name: "Resume IntentOS" }).click();
  await expect(page.getByText(/No task, command or schedule can run/)).toHaveCount(0);
});

test("works in a narrow window and by keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 520, height: 800 });
  await page.goto("/");
  await page.keyboard.press("Control+k");
  await page.keyboard.type("list my notes");
  await page.keyboard.press("Enter");
  await state(page, "Done");
  for (const h of ["command", "permissions", "runs", "schedules", "templates"]) {
    await page.goto(`/#/${h}`);
    await page.waitForTimeout(200);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), h).toBeLessThanOrEqual(0);
  }
  await page.goto("/#/command");
  await shot(page, "17-narrow");
});
