import assert from "node:assert/strict";

// Regression for the two published grids. A simulated preview must never
// be used as a stage receipt. Run against live evidence before 11 January.
export async function checkPsb(page) {
  const section = page
    .locator(".plNotices .plNotice")
    .filter({ hasText: "«Деньги в деле»" });
  const panel = section.locator(".plBalanceSheets");
  await panel.waitFor({ timeout: 19000 });
  const rates = panel.locator(".plBaseRates b");
  assert.deepEqual(await rates.allTextContents(), [
    "13,5%",
    "9%",
    "13,5%",
    "12%",
  ]);
  const versions = panel.locator("details");
  assert.equal(await versions.count(), 2);
  for (const [i, date] of ["28.12.2026", "11.01.2027"].entries()) {
    const row = versions.nth(i);
    const header = row.locator("summary");
    assert((await header.innerText()).includes(date));
    await header.click();
    assert.equal(await row.locator("tbody tr").count(), 4);
    assert.equal(await row.locator("thead th").count(), 4 + i);
  }
  assert.deepEqual(await panel.locator("mark").allTextContents(), [
    "13,5%",
    "9%",
  ]);
  const size = page.viewportSize();
  for (const width of [size.width, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await section.scrollIntoViewIfNeeded();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    for (const table of await section.locator(".plScroll").all()) {
      assert(
        await table.evaluate(
          (node) => node.scrollWidth <= node.clientWidth + 1,
        ),
      );
    }
    await section.screenshot({ path: ".local/reports/psb-" + width + ".png" });
  }
  await page.setViewportSize(size);
  await section.locator(":scope > details > summary").click();
  const originals = section.locator(".plBalanceSource");
  assert.equal(await originals.count(), 2);
  assert.equal(await originals.locator("dl dt").count(), 24);
  for (const [i, start] of ["28122026", "11012027"].entries()) {
    const link = originals.nth(i).getByRole("link", { name: /Сайт банка/ });
    assert.equal(
      await link.getAttribute("href"),
      "https://www.psbank.ru/qpstorage/psb/images/business/deposits/dengi_v_dele/tarify_s_" +
        start +
        ".docx",
    );
  }
}

// Service tariffs in RKO books cannot establish an APR or a new connection.
export async function checkAlfaFees(page, tax) {
  const section = page.locator(".plNotices .plNotice").filter({
    hasText: tax
      ? "Налоговая копилка · комиссии"
      : "Накопительный счёт · комиссии",
  });
  const panel = section.locator(".plPackageFees");
  const head = panel.locator("summary");
  await head.waitFor({ timeout: 19000 });
  assert.match(await head.innerText(), /8 из 8/);
  const summary = await section.innerText();
  assert.match(summary, /Специальный выбор/);
  assert.match(summary, /электронных выписках/);
  assert.match(summary, /Операции тарифицируются отдельно/);
  if (tax) assert.match(summary, /ежедневный остаток/);
  await head.click();
  const rows = panel.locator("tbody tr");
  assert.equal(await rows.count(), 8);
  const closed = rows.first();
  assert.match(await closed.innerText(), /Специальный выбор/);
  assert.equal(
    await closed.locator("td").nth(1).innerText(),
    "Закрыто с 24.05.2024",
  );
  const paths = await panel
    .locator("td a")
    .evaluateAll((list) => list.map((a) => a.getAttribute("href")));
  assert.equal(new Set(paths).size, 8);
  assert(paths[0].endsWith(tax ? "#page=47" : "#page=48"));
  assert(
    paths.every((path) => /^\/api\/file\/[a-f0-9]{32}#page=\d+$/.test(path)),
  );
  const size = page.viewportSize();
  for (const width of [size.width, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await section.scrollIntoViewIfNeeded();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    assert(
      await panel
        .locator(".plScroll")
        .evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
    );
    if (width !== 320)
      await section.screenshot({
        path:
          ".local/reports/alfa-" + (tax ? "tax-" : "savings-") + width + ".png",
      });
  }
  await page.setViewportSize(size);
  await section.locator(":scope > details > summary").click();
  const books = section.locator(".plBalanceSource");
  assert.equal(await books.count(), 8);
  assert.equal(await books.locator("dl dt").count(), tax ? 33 : 17);
  const passages = await books
    .locator('a[href^="/api/file/"]')
    .evaluateAll((list) => list.map((a) => a.getAttribute("href")));
  assert.deepEqual(paths.sort(), passages.sort());
  assert.match(
    await books
      .locator("dd")
      .allInnerTexts()
      .then((lines) => lines.join(" ")),
    tax ? /не подключается/ : /не открывается/,
  );
}
