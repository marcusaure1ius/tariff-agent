import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";

await offlineFixture(
  "tests/term-options-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const notes = page.locator(".plNotice");
    const first = notes.first();
    const block = first.locator(".plActiveBand");
    await block.waitFor();
    assert.equal(await notes.count(), 5);
    assert.equal(await page.locator(".plActiveBand").count(), 1);
    assert.equal(await notes.last().locator(".plOptions").count(), 0);
    assert.match(await block.innerText(), /181/);
    assert.match(await block.innerText(), /10,80%/);
    assert.match(await block.innerText(), /9,80%/);
    assert.doesNotMatch(await block.innerText(), /0,03/);
    assert.match(await first.innerText(), /0,03% годовых/);
    assert.match(await notes.nth(1).innerText(), /Выбран досрочный возврат/);
    assert.match(await notes.nth(2).innerText(), /менее 1 000/);
    const control = first.getByText(/Все сроки и ставки/);
    await control.focus();
    await page.keyboard.press("Enter");
    const table = first.getByRole("table", {
      name: "Ставки по сроку и опции закрытия",
    });
    await table.waitFor();
    assert.ok(
      await first
        .locator(".plScroll")
        .evaluate((x) => x.scrollHeight <= x.clientHeight + 1),
    );
    assert.equal(await table.locator("tbody tr").count(), 12);
    const current = table.locator('[aria-current="true"]');
    assert.match(await current.innerText(), /181–210/);
    assert.match(await current.innerText(), /10,80%/);
    assert.equal(
      await page.locator('tbody tr[aria-current="true"]').count(),
      1,
    );
    assert.ok(
      await page.evaluate(() =>
        [
          document.documentElement,
          ...document.querySelectorAll(
            ".plOptions,.plNotice,.plOptions .plScroll",
          ),
        ].every((x) => x.scrollWidth <= x.clientWidth + 2),
      ),
      String(width),
    );
    if (process.env.PREVIEW)
      await first.screenshot({
        path: ".local/reports/term-options-" + width + ".png",
      });
    const ref = first.getByText(/Что написано у банка/);
    await ref.focus();
    await page.keyboard.press("Space");
    for (const n of [14, 15]) {
      const link = first.getByRole("link", { name: "Стр. " + n, exact: true });
      const dest = await link.getAttribute("href");
      assert.equal(dest, "/api/file/" + "a".repeat(32) + "#page=" + n);
    }
  },
);
