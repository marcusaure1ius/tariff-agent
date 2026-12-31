import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright";

function fixture(action, input) {
  return execFileSync(".venv/bin/python", ["tests/wb_example.py", action], {
    env: { ...process.env, PYTHONPATH: "." },
    input,
    maxBuffer: 2000000,
  });
}
const temp = await mkdtemp(path.join(os.tmpdir(), "radar-workbook-"));
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
try {
  const filename = path.join(temp, "example.html");
  await writeFile(filename, fixture("render"));
  for (const width of [1430, 900, 390, 320]) {
    const context = await browser.newContext({
      viewport: { width, height: 864 },
      locale: "ru-RU",
      offline: true,
      acceptDownloads: true,
    });
    const page = await context.newPage();
    page.setDefaultTimeout(4500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (/^https?:/.test(r.url())) errors.push("Unexpected request");
    });
    await page.goto(pathToFileURL(filename).href);
    const field = (id) => page.locator("#" + id);
    const click = (id) => field(id).click();
    const select = (id, value) => field(id).selectOption(String(value));
    const fill = (id, value) => field(id).fill(value);
    const status = () => field("progress").innerText();
    const jsonDownload = async (id) => {
      const pending = page.waitForEvent("download");
      await click(id);
      const dl = await pending;
      return JSON.parse(await readFile(await dl.path(), "utf8"));
    };
    const importDraft = async (payload) =>
      field("file").setInputFiles({
        name: "test.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(payload)),
      });
    assert.equal(await page.locator("img").count(), 1);
    assert.equal(
      await field("page").evaluate((node) => node.naturalWidth > 500),
      true,
    );
    assert.equal(await field("mode").inputValue(), "grid");
    assert.equal(await status(), "Заполнено 0 из 2");
    assert.equal(await field("rate-0").inputValue(), "");
    assert.equal(await field("start").inputValue(), "");
    assert.equal(await field("term-0").inputValue(), "");
    assert.equal(await field("period").inputValue(), "");
    assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
    await click("finish");
    assert.equal(await field("period").getAttribute("aria-invalid"), "true");
    await fill("reviewer", "expert-qa");
    await select("period", 3);
    await select("method", 4);
    await fill("start", "2025-01-11");
    await fill("end", "2025-01-10");
    await select("boundary", "inclusive");
    await click("next");
    assert.equal(await field("end").getAttribute("aria-invalid"), "true");
    await fill("end", "2025-01-17");
    await select("period", 1);
    assert.equal(await field("until").isVisible(), false);
    await fill("context", "RUB 1000–4000, last day");
    await fill("term-0", "19 days");
    await select("kind-0", 3);
    await fill("rate-0", "2,11%");
    await click("next");
    assert.equal(await field("term-1").getAttribute("aria-invalid"), "true");
    assert.equal(await field("highlight").isVisible(), true);
    await fill("term-1", "39 days");
    await select("kind-1", 3);
    await fill("rate-1", "2,1.7");
    await click("next");
    assert.equal(await field("rate-1").getAttribute("aria-invalid"), "true");
    await fill("rate-1", "2.17");
    await page.locator(".locator").nth(1).click();
    await click("plus");
    assert.equal(await field("scale").innerText(), "125%");
    assert.ok(
      await field("highlight").evaluate((el) => parseFloat(el.style.left) > 50),
    );
    await click("fit");
    await click("return");
    assert.equal(
      await page.evaluate(() => document.activeElement.id),
      "term-1",
    );
    assert.equal(await status(), "Заполнено 1 из 2");
    await select("mode", "manual");
    assert.equal(await field("rate-0").inputValue(), "");
    await select("mode", "grid");
    assert.equal(await field("rate-0").inputValue(), "2,11");
    await click("next");
    assert.equal(await field("mode").inputValue(), "manual");
    assert.equal(
      await field("mode").locator("option").first().isDisabled(),
      true,
    );
    await click("pageNext");
    assert.equal(await field("pageLabel").innerText(), "Страница 2 из 2");
    await click("add");
    assert.equal(await field("page-1").inputValue(), "2");
    await page.locator(".remove").last().click();
    assert.equal(await page.locator(".entry").count(), 1);
    await select("mode", "unclear");
    await fill("note", "Мало");
    await click("finish");
    assert.equal(await field("note").getAttribute("aria-invalid"), "true");
    await fill("note", "Нельзя установить валюту");
    const draft = await jsonDownload("save");
    assert.equal(draft.index, 1);
    await page.reload();
    assert.equal(await field("note").inputValue(), "Нельзя установить валюту");
    assert.equal(await status(), "Заполнено 2 из 2");
    await fill("note", "Исправленный текст");
    await importDraft({ ...draft, key: "y" });
    await page.getByText(/Нужен черновик/).waitFor();
    assert.equal(await field("note").inputValue(), "Исправленный текст");
    await importDraft(draft);
    await click("cancel");
    assert.equal(await field("note").inputValue(), "Исправленный текст");
    await importDraft(draft);
    await click("apply");
    assert.equal(await field("note").inputValue(), "Нельзя установить валюту");
    await select("mode", "manual");
    await select("period", 1);
    await select("method", 4);
    await fill("start", "2025-01-11");
    await fill("context", "RUB 1000–4000, last day");
    await fill("note", "");
    await fill("term-0", "19 days");
    await select("kind-0", 3);
    await fill("rate-0", "2,11");
    await click("add");
    await fill("term-1", "39 days");
    await select("kind-1", 3);
    await fill("rate-1", "2.17");
    await fill("reviewer", "!");
    await click("finish");
    assert.equal(await field("reviewer").getAttribute("aria-invalid"), "true");
    await fill("reviewer", "expert-qa");
    const output = await jsonDownload("finish");
    const stored = Object.values(output.answers);
    const grid = stored.find((r) => r.mode === "grid");
    assert.equal(grid.rows[0].rate, "2,11");
    assert.equal(grid.end, "");
    assert.equal(grid.boundary, "");
    assert.equal(await page.evaluate(() => document.body.scrollWidth), width);
    assert.deepEqual(errors, []);
    if (width === 320 || width === 1430) {
      const result = JSON.parse(fixture("check", JSON.stringify(output)));
      assert.equal(result.documents, 2);
      assert.deepEqual(result.modes, { grid: 1, manual: 1 });
      assert.equal(result.cells.confirmed, 1);
      assert.equal(result.cells.manual, 2);
      assert.equal(result.eligible, false);
    }
    console.log("Offline schedule review", width, "passed");
    await context.close();
  }
} finally {
  await browser.close();
  await rm(temp, { recursive: true, force: true });
}
