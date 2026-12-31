import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/book-changes-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const compare = page.getByRole("button", { name: "Что изменилось" });
    const panel = page.getByRole("dialog");
    const block = panel.locator(".bookCompare");
    await compare.click();
    await block.waitFor();
    assert.equal(await block.locator("details[open]").count(), 1);
    const pageSix = block.locator("details[open]");
    assert.match(await pageSix.innerText(), /Переводы в другие банки/);
    assert.equal(await pageSix.locator("mark").count(), 2);
    assert.match(await pageSix.innerText(), /2,80/);
    assert.match(await pageSix.innerText(), /2,50/);
    assert.equal(await pageSix.getByText("Повторов в тексте · 4").count(), 2);
    for (const [n, key] of ["a", "b"].entries()) {
      assert.equal(
        await pageSix.locator("a").nth(n).getAttribute("href"),
        "/api/file/" + key.repeat(32) + "#page=6",
      );
    }
    if (process.env.PREVIEW)
      await page.screenshot({
        animations: "disabled",
        path: ".local/reports/book-side-" + width + ".png",
      });
    const last = block.locator("details").last();
    await last.locator("summary").focus();
    await page.keyboard.press("Enter");
    await last.getByText("Фрагмент отсутствует").waitFor();
    assert.match(await last.innerText(), /Показана часть текста/);
    assert.match(await last.innerText(), /<b>Название<\/b>/);
    assert.equal(await last.locator("a").count(), 1);
    assert.equal(
      await last.locator("a").getAttribute("href"),
      "/api/file/" + "b".repeat(32) + "#page=8",
    );
    assert.ok(await block.evaluate((x) => x.clientWidth + 1 >= x.scrollWidth));
    await page.keyboard.press("Escape");
    await panel.waitFor({ state: "hidden" });
    await page.getByText("Всё прочитано").waitFor();
    await page.getByText("Сменить вид").click();
    await compare.click();
    await pageSix.waitFor();
  },
);
