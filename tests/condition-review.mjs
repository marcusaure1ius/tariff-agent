import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright";

function fixture(action, input) {
  return execFileSync(
    ".venv/bin/python",
    ["tests/condition_example.py", action],
    {
      env: { ...process.env, PYTHONPATH: "." },
      input,
      maxBuffer: 2_000_000,
    },
  );
}
const folder = await mkdtemp(path.join(os.tmpdir(), "conditions-review-"));
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
try {
  const f = path.join(folder, "sample.html");
  await writeFile(f, fixture("render"));
  for (const width of [1440, 960, 390, 320]) {
    const ctx = await browser.newContext({
      offline: true,
      acceptDownloads: true,
      viewport: { width, height: 900 },
      locale: "ru-RU",
    });
    const p = await ctx.newPage();
    p.setDefaultTimeout(3500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (/^https?:/.test(r.url())) errors.push("Unexpected request");
    });
    p.on("dialog", (d) => d.accept());
    await p.goto(pathToFileURL(f).href);
    const field = (id) => p.locator("#" + id);
    const choose = (id, s) => field(id).selectOption(String(s));
    const fill = (id, s) => field(id).fill(s);
    const click = (id) => field(id).click();
    const result = () => field("progress").innerText();
    const checkWidth = async () => {
      const bad = await p.evaluate(() =>
        ["html", "aside", "#fields", "nav", "header", ".viewerbar"].filter(
          (css) =>
            Array.from(document.querySelectorAll(css)).some(
              (x) => x.scrollWidth > x.clientWidth + 1,
            ),
        ),
      );
      assert.deepEqual(bad, [], String(width));
    };
    const download = async (id) => {
      const event = p.waitForEvent("download");
      await click(id);
      const response = await event;
      return JSON.parse(await readFile(await response.path(), "utf8"));
    };
    const upload = async (data) =>
      field("file").setInputFiles({
        name: "sample.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(data)),
      });
    assert.deepEqual(errors, []);
    assert.equal(await result(), "0 из 4");
    assert.equal(await p.locator("img").count(), 1);
    assert.ok(await p.locator("img").evaluate((x) => x.naturalWidth > 500));
    await fill("reviewer", "R71");
    await click("tab-pairs");
    await choose("mode", "changed");
    assert.match(await field("hint").innerText(), /обоих документов/);
    await click("blank");
    for (let n = 0; n < 2; n++) {
      await choose("mode", "classic");
      await choose("period", "3");
      await fill("start", "2025-02-26");
      await fill("end", "2025-02-10");
      await choose("boundary", "inclusive");
      assert.match(await field("hint").innerText(), /границы/);
      await fill("end", "2025-03-02");
      await choose("r0-topic", "maturity");
      await choose("r0-page", 1);
      await fill("r0-value", "Срок размещения 19 дней");
      await click("add");
      assert.equal(await result(), n + " из 4");
      await p.getByRole("button", { name: "Удалить строку 2" }).click();
      assert.equal(await result(), n + 1 + " из 4");
      await checkWidth();
      await click("forward");
    }
    assert.match(await p.locator("blockquote").innerText(), /<script>throw 7/);
    assert.equal(await field("location").locator("option").count(), 2);
    for (let i = 0; i < 2; i++) {
      await choose("location", i);
      const heading = await field("location")
        .locator("option:checked")
        .innerText();
      const ix = heading.split("стр. ")[1];
      assert.match(
        await p.locator(".source").innerText(),
        new RegExp("Страница " + ix + " из"),
      );
    }
    await choose("choice", 0);
    assert.match(await field("hint").innerText(), /чего не хватает/);
    await choose("choice", 1);
    assert.equal(await result(), "3 из 4");
    await checkWidth();
    await click("next");
    assert.equal(await p.locator("img").count(), 2);
    await p
      .getByRole("button", { name: "Увеличить · Ранняя редакция" })
      .click();
    assert.equal(
      await p
        .locator("img")
        .first()
        .evaluate((el) => el.style.width),
      "125%",
    );
    assert.equal(
      await p
        .locator("img")
        .last()
        .evaluate((el) => el.style.width),
      "100%",
    );
    await p
      .getByRole("button", { name: "По ширине · Ранняя редакция" })
      .click();
    await choose("r0-topic", "maturity");
    await choose("r0-left", 2);
    await choose("r0-right", 1);
    await fill("r0-before", "19 дней");
    await fill("r0-after", "19 ДНЕЙ");
    assert.equal(await result(), "3 из 4");
    await fill("r0-after", "39 дней");
    assert.equal(await result(), "4 из 4");
    await checkWidth();
    if (width > 1010) {
      const area = await field("fields").boundingBox();
      const selected = await field("r0-after").boundingBox();
      assert.ok(
        selected.y >= area.y &&
          selected.y + selected.height <= area.y + area.height + 1,
      );
    }
    if (process.env.COMPARE_SHOTS)
      await p.screenshot({
        path: path.join(
          process.env.COMPARE_SHOTS,
          "condition-" + width + ".png",
        ),
        fullPage: true,
      });
    const draft = await download("save");
    await p.reload();
    assert.equal(await result(), "4 из 4");
    assert.equal(await field("r0-after").inputValue(), "39 дней");
    await upload({ ...draft, key: "incorrect" });
    await field("storage").filter({ hasText: "не подошёл" }).waitFor();
    assert.equal(await result(), "4 из 4");
    await choose("mode", "unclear");
    assert.equal(await result(), "3 из 4");
    await upload(draft);
    await field("storage").filter({ hasText: "Черновик открыт" }).waitFor();
    assert.equal(await result(), "4 из 4");
    const data = await download("export");
    const outcome = JSON.parse(fixture("check", JSON.stringify(data)));
    assert.deepEqual(outcome.pairs, { changed: 1 });
    assert.deepEqual(outcome.clauses, { confirmed: 1 });
    assert.equal(outcome.eligible, false);
    assert.equal(outcome.unresolved, 0);
    await click("tab-documents");
    await fill("r0-value", "Другой срок\n35 дней");
    assert.equal(await result(), "3 из 4");
    await click("blank");
    assert.match(await field("hint").innerText(), /исправили/);
    await choose("mode", "changed");
    assert.equal(await field("r0-after").inputValue(), "39 дней");
    assert.equal(await result(), "4 из 4");
    await click("tab-documents");
    await choose("mode", "unclear");
    await fill("note", "Не читается вторая строка");
    assert.equal(await result(), "3 из 4");
    await click("blank");
    await choose("mode", "unclear");
    await fill("note", "Срок размещения неизвестен");
    const pending = JSON.parse(
      fixture("check", JSON.stringify(await download("export"))),
    );
    assert.equal(pending.unresolved, 2);
    assert.deepEqual(errors, []);
    console.log("Offline condition review", width, "OK");
    await ctx.close();
  }
} finally {
  await browser.close();
  await rm(folder, { recursive: true, force: true });
}
