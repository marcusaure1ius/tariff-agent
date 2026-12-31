import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";

await offlineFixture(
  "tests/edition-example.jsx",
  [320, 390, 768, 1440],
  async (page) => {
    const rows = page.locator(".inboxItem");
    const first = rows.first();
    const search = page.getByLabel("Поиск по уведомлениям");
    await first.locator("summary").waitFor();
    assert.equal(await rows.count(), 4);
    const noOverflow = async () =>
      assert.equal(
        await page.evaluate(() => {
          const items = [
            document.documentElement,
            ...document.querySelectorAll(
              ".inboxItem, .inboxContent, .accountEdition, .accountEdition table",
            ),
          ];
          return items.some((x) => x.scrollWidth > x.clientWidth + 2);
        }),
        false,
      );
    await noOverflow();
    await first.locator("summary").focus();
    await page.keyboard.press("Enter");
    const only = first.getByLabel("Только различия");
    assert.ok(await only.isChecked());
    assert.equal(await first.locator("table").count(), 1);
    assert.equal(await first.locator("tbody tr").count(), 2);
    assert.match(await first.locator("tbody").innerText(), /Без начисления/);
    assert.equal(await first.getByRole("link").count(), 2);
    assert.equal(
      await first.getByRole("link").last().getAttribute("href"),
      "https://example.invalid/after.pdf",
    );
    await only.uncheck();
    assert.equal(await first.locator("tbody tr").count(), 8);
    assert.equal(await first.locator("tbody strong").count(), 2);
    assert.equal(await first.locator("table").count(), 2);
    await noOverflow();
    assert.equal(await rows.nth(1).locator("details,table").count(), 0);
    assert.match(await rows.nth(1).innerText(), /С пробелами/);
    assert.doesNotMatch(await rows.nth(1).innerText(), /%/);
    await rows.nth(2).locator("summary").click();
    assert.equal(await rows.nth(2).locator("tbody tr").count(), 4);
    assert.equal(await rows.nth(2).getByLabel("Только различия").count(), 0);
    assert.equal(await rows.nth(3).locator(".accountEdition").count(), 0);
    assert.match(await rows.nth(3).innerText(), /О новой цене/);
    await search.fill("Учебный 61-го 3.15%");
    assert.equal(await rows.count(), 1);
    assert.equal(await first.locator("tbody tr").count(), 1);
    assert.ok(await first.locator("tbody").isVisible());
    assert.match(await first.locator("tbody").innerText(), /3,15%/);
    await search.fill("61-го 8.5%");
    await page.getByText("Здесь пока нет событий").waitFor();
    await search.fill("новые счета 8.5%");
    assert.equal(await rows.count(), 1);
    await first
      .getByRole("button", { name: "Отметить прочитанным", exact: true })
      .click();
    await search.fill("");
    await page.getByLabel("Только непрочитанные").check();
    assert.equal(await rows.count(), 2);
    await noOverflow();
  },
);
