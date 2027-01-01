import { expect, test } from "@playwright/test";
import { home, stubApi } from "./fixtures";

test("home shows the verdict and the asks", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/");
  await expect(page.getByText("2 things need you")).toBeVisible();
  await expect(page.getByRole("option")).toHaveCount(2);
  await expect(page.getByText("grading run 4 of 6")).toHaveCount(0);
});

test("a number key waits for Undo and sends nothing when undone", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/");
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.keyboard.press("1");
  await expect(page.getByRole("status", { name: "Undo" })).toContainText("Move marker");
  await page.getByRole("button", { name: "Undo" }).click();
  await page.waitForTimeout(5500);
  expect(calls).not.toContain("POST /api/home/do");
});

test("Cmd+K finds a session and opens it", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/");
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("combobox").fill("nightly agents");
  await expect(page.locator("[cmdk-item]").first()).toContainText("Nightly agents dashboard");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/agent\/neo\/w5%3Ap1\/s2$/);
  await expect(page.getByText("Graded run 3 of 6.")).toBeVisible();
});

test("a sent message shows before the server answers", async ({ page }) => {
  await stubApi(page, [], { slowSendMs: 2000 });
  await page.goto("./#/agent/neo/w5%3Ap1/s2");
  await expect(page.getByText("Graded run 3 of 6.")).toBeVisible();
  const box = page.getByRole("textbox", { name: "Message" });
  await box.fill("now run the tests");
  const started = Date.now();
  await box.press("Enter");
  await expect(page.getByText("now run the tests")).toBeVisible();
  await expect(page.getByText("Sending")).toBeVisible();
  expect(Date.now() - started).toBeLessThan(1000);
  await expect(box).toHaveValue("");
});

test("the palette switches to the dark theme", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/");
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("combobox").fill("theme dark");
  await page.keyboard.press("Enter");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("a phone-width window has no sideways scroll", async ({ page }) => {
  await stubApi(page, []);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("./#/");
  await expect(page.getByRole("option")).toHaveCount(2);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(wide).toBe(false);
  await expect(page.getByRole("button", { name: /Move marker/ })).toBeVisible();
});

test("Sessions filters by status and opens a session with its summary", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("/v2/#/");
  await page.getByRole("link", { name: "Sessions", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sessions" })).toBeVisible();
  await page.getByRole("link", { name: /^In progress/ }).click();
  await expect(page).toHaveURL(/#\/sessions\/progress$/);
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await page.getByRole("listitem").first().click({ position: { x: 700, y: 12 } });
  await expect(page.getByRole("heading", { name: "Three of six runs graded, all passing" })).toBeVisible();
  await expect(page.locator(".side").getByText("1 of 2 done")).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/#\/sessions\/progress$/);
});

test("N opens New task, and number keys do not act on Home behind it", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/");
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.keyboard.press("n");
  const dialog = page.getByRole("dialog", { name: "New task" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("radio", { name: "Claude" }).focus();
  await page.keyboard.press("1");
  await expect(page.getByRole("status", { name: "Undo" })).toHaveCount(0);
  await dialog.getByLabel("Task").fill("check the nightly build");
  await page.keyboard.press("ControlOrMeta+Enter");
  await expect(page).toHaveURL(/#\/agent\/neo\/w5%3Ap1$/);
  expect(calls).toContain("POST /api/live");
  expect(calls).not.toContain("POST /api/home/do");
});

test("Settings shows the default agent and usage", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/");
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(page.getByRole("radio", { name: "Claude" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByRole("meter", { name: "7-day limit" }).first()).toHaveAttribute("aria-valuenow", "40");
  expect(calls.filter((c) => c.startsWith("POST"))).toEqual([]);
});

test("PRs lists a failing PR and Fix CI opens the agent", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/");
  await page.getByRole("link", { name: "PRs", exact: true }).click();
  await expect(page.getByText("1 failing CI.")).toBeVisible();
  await page.getByRole("button", { name: /flaky login test/ }).click();
  await page.getByRole("button", { name: "Fix CI with Claude" }).click();
  await expect(page).toHaveURL(/#\/agent\/neo\/w8%3Ap1$/);
  expect(calls).toContain("POST /api/work/fix");
});

test("Watches: open a finding and start a task from it, filled in", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/");
  await page.getByRole("link", { name: "Watches", exact: true }).click();
  await page.getByRole("link", { name: /Login 500s on stage/ }).click();
  await expect(page).toHaveURL(/#\/watches\/f1$/);
  const pane = page.getByRole("region", { name: "Login 500s on stage" });
  await expect(pane.getByText("Since 14:00 the login handler throws.")).toBeVisible();
  await pane.getByRole("button", { name: "Fix", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "New task" });
  await expect(dialog.getByLabel("Task")).toHaveValue("Fix the login handler");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  expect(calls.filter((c) => c.startsWith("POST"))).toEqual([]);
});

test("History searches past conversations and opens one", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/history");
  await expect(page.getByRole("link", { name: /Older work/ })).toBeVisible();
  const box = page.getByRole("searchbox", { name: "Search every agent conversation" });
  await box.fill("pages");
  await box.press("Enter");
  await expect(page.getByText("You: publish to pages")).toBeVisible();
  expect(calls.filter((c) => c.startsWith("POST"))).toEqual([]);
});

test("a live run opens as its agent, where you can write to it", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/run/live-1");
  await expect(page).toHaveURL(/#\/agent\/neo\/w5%3Ap1\/s2$/);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeEnabled();
  expect(calls).not.toContain("POST /api/runs/live-1/message");
});

test("a live run whose terminal moved on shows its log, and says how to continue", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/run/live-2");
  await expect(page.getByText("This session has ended.")).toBeVisible();
  await page.getByRole("link", { name: "Open its run" }).click();
  await expect(page).toHaveURL(/#\/run\/live-2\/log$/);
  await expect(page.getByRole("heading", { name: "Live run" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message" })).toBeDisabled();
  await expect(page).toHaveURL(/#\/run\/live-2\/log$/);
  expect(calls).not.toContain("POST /api/runs/live-2/message");
});

test("the run page keeps its title in view, and its links open", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/run/20261218-120000-abcdef/log");
  const link = page.getByRole("link", { name: "#7" });
  await page.getByRole("button", { name: "Show more" }).click();
  await link.scrollIntoViewIfNeeded();
  expect(await page.locator(".convo").evaluate((el) => el.scrollTop)).toBeGreaterThan(300);
  await expect(page.getByRole("heading", { name: "Weekly numbers" })).toBeInViewport();
  await expect(page.getByRole("link", { name: "Slack thread" })).toHaveAttribute("href", "https://example.invalid/p2");
  await expect(page.getByRole("cell", { name: "pass" })).toBeVisible();
  await page.context().route("https://example.invalid/**", (r) => r.fulfill({ body: "opened" }));
  const [opened] = await Promise.all([page.waitForEvent("popup"), link.click()]);
  expect(opened.url()).toBe("https://example.invalid/pull/7");
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/run.png` });
});

test("a session row opens the task, and its thread link opens Slack", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/sessions");
  await expect(page.getByRole("listitem")).toHaveCount(3);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/sessions.png` });
  await page.getByRole("button", { name: "Latest status of Fix the export" }).click();
  await page.context().route("https://example.invalid/**", (r) => r.fulfill({ body: "slack" }));
  const [opened] = await Promise.all([page.waitForEvent("popup"), page.getByRole("link", { name: "Slack thread" }).click()]);
  expect(opened.url()).toBe("https://example.invalid/p1");
  await page.bringToFront();
  await page.getByRole("listitem").first().click({ position: { x: 700, y: 12 } }); // on the row, away from its links
  await expect(page).toHaveURL(/#\/agent\/neo\/w5%3Ap1\/s2$/);
});

test("a run shows its pictures, and they open large", async ({ page }) => {
  await stubApi(page, []);
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
  await page.route("**/api/runs/20261218-120000-abcdef/media**", (r) => r.fulfill({ json: { media: ["one.png", "two.png"].map((name) => ({ key: name, name, type: "image", size: 9, mtime: 1, refs: [name] })) } }));
  await page.route("**/api/runs/20261218-120000-abcdef/media/*", (r) => r.fulfill({ contentType: "image/png", body: png }));
  await page.goto("./#/run/20261218-120000-abcdef/log");
  await page.getByRole("region", { name: "Pages, images and videos" }).getByRole("button", { name: "Open two.png" }).click();
  await expect(page.getByRole("dialog", { name: "two.png" })).toBeVisible();
  await page.getByRole("button", { name: "Previous" }).click(); // the first one: the keys must still work
  await expect(page.getByRole("dialog", { name: "one.png" })).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("dialog", { name: "two.png" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("a link from Slack opens the page an agent made, cut off from the dashboard", async ({ page }) => {
  await stubApi(page, []);
  const html = `<!doctype html><button onclick="this.textContent='worked'">try</button><p id=a></p><script>
    let seen = "";
    try { seen += parent.document.title; } catch { seen += "no parent, "; }
    try { seen += document.cookie; } catch { seen += "no cookies, "; }
    fetch("/api/home").then(() => "api", () => "no api").then((s) => { a.textContent = seen + s; });
  </script>`;
  const file = { key: "k1", name: "why-it-failed.neo.html", type: "page", size: 9, mtime: 1, refs: ["why-it-failed.neo.html"] };
  await page.route("**/api/runs/20261218-120000-abcdef/media**", (r) => r.fulfill({ json: { media: [file] } }));
  await page.route("**/api/runs/20261218-120000-abcdef/media/*", (r) => r.fulfill({
    contentType: "text/html", body: html,
    headers: { "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; sandbox allow-scripts" },
  }));
  await page.goto("./#/run/20261218-120000-abcdef/page/why-it-failed.neo.html");
  const frame = page.frameLocator("iframe");
  await expect(async () => { // a click can come before Chrome sends clicks to a new sandboxed frame
    await frame.getByRole("button").click();
    await expect(frame.getByRole("button", { name: "worked" })).toBeVisible({ timeout: 500 });
  }).toPass({ timeout: 10000 });
  await expect(frame.locator("#a")).toHaveText("no parent, no cookies, no api");
  await page.getByRole("dialog").getByRole("button", { name: /^Close/ }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).toHaveURL(/#\/run\/20261218-120000-abcdef$/);
});

test("a page saved again stays open in its new version, and doesn't take you from what you opened next", async ({ page }) => {
  await stubApi(page, []);
  let version = 1;
  const row = (key: string, name: string, type: string) => ({ key, name, type, size: 9, mtime: 1, refs: [name] });
  await page.route("**/api/runs/20261218-120000-abcdef/media**", (r) => r.fulfill({ json: { media: [row(`k${version}`, "why.neo.html", "page"), row("p", "one.png", "image")] } }));
  await page.route("**/api/runs/20261218-120000-abcdef/media/*", (r) => r.fulfill({ contentType: "text/html", body: `<!doctype html><p>version ${r.request().url().slice(-1)}</p>` }));
  await page.goto("./#/run/20261218-120000-abcdef/page/why.neo.html");
  await expect(page.frameLocator("iframe").getByText("version 1")).toBeVisible();
  version = 2;
  await expect(page.frameLocator("iframe").getByText("version 2")).toBeVisible({ timeout: 20000 });
  await expect(page).toHaveURL(/page\/why\.neo\.html$/);
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByRole("dialog", { name: "one.png" })).toBeVisible();
});

test("the keyboard moves through sessions and opens one", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/sessions");
  await page.getByText("Weekly numbers").waitFor();
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await expect(page.locator(".srow.sel")).toContainText("Weekly numbers");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/run\/20261218-120000-abcdef/);
  await page.goBack();
  await page.keyboard.press("/");
  await expect(page.getByRole("searchbox")).toBeFocused();
});

test("an attached file goes with the message", async ({ page }) => {
  await stubApi(page, []);
  let sent = "";
  await page.route("**/api/uploads**", (r) => r.fulfill({ status: 201, json: { path: "/h/neo-files/1/notes.txt" } }));
  await page.route("**/api/agents/neo/**/prompt", (r) => { sent = r.request().postDataJSON().text; return r.fulfill({ json: { ok: true } }); });
  await page.goto("./#/agent/neo/w5%3Ap1/s2");
  await page.getByTestId("attach-input").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
  await expect(page.getByRole("list", { name: "Attached files" })).toContainText("notes.txt");
  const box = page.getByRole("textbox", { name: "Message" });
  await box.fill("read this");
  await box.press("Enter");
  await expect(page.getByText("Attached: notes.txt")).toBeVisible();
  expect(sent).toContain("/h/neo-files/1/notes.txt");
});

test("closing a task takes it off the list, and Undo brings it back", async ({ page }) => {
  const calls: string[] = [];
  await stubApi(page, calls);
  await page.goto("./#/sessions");
  const row = page.getByRole("listitem").filter({ hasText: "Old question" });
  await row.hover();
  await row.getByRole("button", { name: "Close Old question" }).click();
  await expect(row).toHaveCount(0);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(row).toHaveCount(1);
  expect(calls).not.toContain("POST /api/tasks/close");
});

test("on a phone every page is one tap away and a row opens to its status", async ({ page }) => {
  await stubApi(page, []);
  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto("./#/sessions");
  const inside = async (name: string) => {
    const box = await page.getByRole("navigation", { name: "Pages" }).getByRole("link", { name, exact: true }).boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(360);
    expect(box!.height).toBeGreaterThanOrEqual(40);
  };
  for (const name of ["Home", "Sessions", "Watches", "PRs", "History", "Memory", "Settings"]) await inside(name);
  await expect(page.getByRole("button", { name: "New task" }).first()).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "Latest status of Weekly numbers" }).click();
  const panel = page.getByRole("region", { name: "Latest status" });
  await expect(panel.getByRole("link", { name: "Open the task" })).toBeVisible();
  await expect(page).toHaveURL(/#\/sessions$/); // the row's own link stays under the button
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
});

test("an item uses the room it has", async ({ page }) => {
  await stubApi(page, []);
  await page.setViewportSize({ width: 1500, height: 850 });
  await page.goto("./#/item/run%3Aa");
  const text = await page.locator(".doc").boundingBox();
  const side = await page.locator(".item-side").boundingBox();
  expect(text!.x).toBeLessThan(310); // right beside the list
  expect(text!.width).toBeGreaterThan(700);
  expect(side!.x).toBeGreaterThanOrEqual(text!.x + text!.width - 1);
});

test("the next item does not show the last one's summary", async ({ page }) => {
  await stubApi(page, []);
  await page.goto("./#/item/run%3Aa");
  const summary = page.locator(".item-side .digest");
  await expect(summary).toBeVisible();
  await page.route("**/api/digest*", () => {}); // the next one's never answers
  await page.keyboard.press("j");
  await expect(page).toHaveURL(/agent%3As1$/);
  await expect(summary).toHaveCount(0);
});

test("titles keep their room on a tablet", async ({ page }) => {
  await stubApi(page, []);
  await page.setViewportSize({ width: 768, height: 1000 });
  await page.goto("./#/sessions");
  expect((await page.locator(".srow .opens").first().boundingBox())!.width).toBeGreaterThan(200);
});

for (const width of [1440, 390]) {
  test(`Later puts a row off from Home at ${width}px`, async ({ page }) => {
    const calls: string[] = [];
    await stubApi(page, calls);
    await page.setViewportSize({ width, height: 844 });
    await page.goto("./#/");
    await expect(page.getByRole("option")).toHaveCount(2);
    await page.getByRole("button", { name: "Remind me later: Let v2.724.1 ship" }).click();
    const menu = page.getByRole("menu", { name: "Remind me" });
    for (const item of await menu.getByRole("menuitem").all()) await expect(item).toBeInViewport({ ratio: 1 });
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/later-${width}.png` });
    await menu.getByRole("menuitem", { name: /Tomorrow/ }).click();
    await expect(page.getByRole("option")).toHaveCount(1);
    await expect.poll(() => calls.includes("POST /api/home/later"), { timeout: 9000 }).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
  });
}

test("Sessions groups tasks by what they ask of you", async ({ page }) => {
  await stubApi(page, []);
  const at = Math.floor(Date.now() / 1000) - 4000, base = { bucket: "done", line: "", source: "slack", live: false, at };
  const pr = (number: number, state: string, more = {}) => ({ url: `https://example.invalid/pull/${number}`, number, repo: "shop", state, ...more });
  await page.route("**/api/tasks", (r) => r.fulfill({ json: { total: 7, rows: [
    { ...base, id: "a", title: "Approve the launch", bucket: "needs", group: "you", word: "Your answer" },
    { ...base, id: "b", title: "Fix the call summary", group: "you", word: "PR to review", prs: [pr(7, "OPEN")] },
    { ...base, id: "c", title: "Speed up the export", group: "you", word: "CI failing", prs: [pr(8, "OPEN", { ci: "FAILURE" })] },
    { ...base, id: "d", title: "Company numbers", bucket: "running", group: "progress", word: "Working", line: "Reading the warehouse tables" },
    { ...base, id: "e", title: "Queue alerts in stage and prod", group: "progress", word: "Merged, not live yet", prs: [pr(9, "MERGED", { deploy: "waiting" })] },
    { ...base, id: "f", title: "Pages private by default", group: "close", word: "Live", prs: [pr(10, "MERGED", { deploy: "live" })] },
    { ...base, id: "g", title: "How do refunds work?", group: "close", word: "Done" }] } }));
  for (const [width, height] of [[1440, 850], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.goto("./#/sessions");
    await expect(page.getByRole("region", { name: "Safe to close" }).getByRole("listitem")).toHaveCount(2);
    await expect(page.getByRole("button", { name: "Close all 2" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/groups-${width}.png` });
  }
  await page.getByRole("button", { name: "Latest status of Pages private by default" }).click();
  await expect(page.getByRole("list", { name: "Pull requests" })).toContainText("shop #10 live");
});

for (const [width, scheme] of [[1440, "dark"], [1440, "light"], [390, "dark"]] as const) {
  test(`Home shows only what needs you at ${width}px, ${scheme}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.setViewportSize({ width, height: 844 });
    await stubApi(page, []);
    const at = home.now - 900;
    const pr = (over: object) => ({ url: "https://example.invalid/pull/7", number: 7, repo: "shop-api", state: "OPEN", ...over });
    const review = (id: string, title: string, question: string, over: object) => ({ key: `run:${id}`, kind: "run", title, question, href: `#/run/${id}`, at, pr_href: "https://example.invalid/pull/7",
      task: { id, title, bucket: "done", word: question, line: "", at, live: false, prs: [pr(over)] } });
    const full = { ...home, unfinished: [{ key: "run:u", kind: "run", title: "Migrate the orders table", href: "#/run/u", at, line: "half the rows moved", result: "partial" }],
      reviews: [review("p1", "HubSpot search fix", "PR to review", { ci: "SUCCESS" }), review("p2", "Retry calendar sync when the provider times out", "CI failing", { ci: "FAILURE" })] };
    const serve = (body: object) => page.route("**/api/home?*", (r) => r.fulfill({ contentType: "application/json", body: JSON.stringify(body) }));
    const shot = async (name: string) => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/home-${name}-${width}-${scheme}.png`, fullPage: true }); };
    await serve({ ...full, decide: home.decide.slice(0, 1), unfinished: [] });
    await page.goto("./#/");
    await expect(page.getByRole("option")).toHaveCount(3);
    await expect(page.locator(".track").first().locator("li")).toHaveCount(4);
    await expect(page.getByText(/QueueStale|Nightly agents|safe to close|put off/)).toHaveCount(0);
    await shot("three");
    await serve(full);
    await page.reload();
    await expect(page.getByRole("option")).toHaveCount(5);
    await shot("five");
    if (width > 720) await page.setViewportSize({ width: 1024, height: 844 }); // the menu of the first card stays on the page
    await page.getByRole("button", { name: /^Remind me later/ }).first().click();
    for (const item of await page.getByRole("menuitem").all()) await expect(item).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Escape");
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false);
    await serve({ ...home, decide: [] });
    await page.reload();
    await expect(page.getByText("All clear")).toBeVisible();
    await expect(page.getByRole("option")).toHaveCount(0);
    await shot("clear");
  });
}
