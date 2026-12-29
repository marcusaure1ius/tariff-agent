import { chromium } from "playwright";
import assert from "node:assert/strict";
import { choose } from "./select-helper.mjs";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ reducedMotion: "reduce" });
page.setDefaultTimeout(5000);
const errors = [];
page.on("pageerror", (err) => errors.push(err.message));
const l = (sel) => page.locator(sel);
const visit = (key) => page.goto("http://127.0.0.1:8731/#" + key);
const photo = async (name) => {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: "/tmp/ta-" + name + ".png" });
};
const button = (name) => page.getByRole("button", { name, exact: true });
const rows = l(".productGrid tbody tr");
const close = async () => {
  await page.keyboard.press("Escape");
  await l("dialog").waitFor({ state: "hidden" });
};
try {
  await visit("products");
  await rows.first().waitFor();
  const count = await rows.count();
  assert.ok(count > 25);
  assert.equal(await l(".productGrid thead th").count(), 11);
  assert.equal(await l('[data-family="ip"]').count(), 1);
  for (const width of [1440, 390, 320, 1152]) {
    await page.setViewportSize({ width, height: 900 });
    await photo("products-" + width);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
  }
  await page.setViewportSize({ width: 1440, height: 910 });
  for (const [family, href] of [
    ["nominal", "https://alfabank.ru/sme/rko/nomschet/"],
    ["ausn", "https://alfabank.ru/sme/abp/services/aysn/"],
  ]) {
    const row = l(`[data-family="${family}"]`);
    for (const bank of ["alfa", "sber"]) {
      assert.equal(
        await row.locator(`[data-bank="${bank}"] .productMark.page`).count(),
        1,
      );
    }
    await row.locator('[data-bank="sber"] button').click();
    await l(`dialog .productEvidence a[href="${href}"]`).waitFor();
    await close();
  }
  await page.getByPlaceholder("Найти продукт").fill("АвтоУСН");
  assert.equal(await rows.count(), 1);
  assert.equal(await rows.first().getAttribute("data-family"), "ausn");
  await button("Сбросить фильтры").click();
  await l('[data-family="account"] [data-bank="tbank"] button').click();
  await l(".productRates").first().waitFor();
  assert.equal(await l(".productDetail h3").first().innerText(), "Т-Банк");
  assert.equal(await l(".productDetail h3").nth(1).innerText(), "Альфа-Банк");
  await l(".productDetail").nth(1).locator(".productRates summary").click();
  assert.ok(await l(".productDetail").nth(1).locator(".proof a").count());
  await close();
  await choose(page, "Банк", "Т-Банк");
  assert.equal(await l(".productGrid thead th").count(), 3);
  await choose(page, "Сегмент", "ИП");
  await page.getByPlaceholder("Найти продукт").fill("регистрация");
  assert.equal(await rows.count(), 1);
  await button("Сбросить фильтры").click();
  assert.equal(await rows.count(), count);
  await choose(page, "Предложения", "Сверить с Альфой");
  assert.equal(
    await l('[data-family="nominal"],[data-family="ausn"]').count(),
    0,
  );
  assert.equal(await l("[data-bank=alfa] .productMark.page").count(), 0);
  await button("Сбросить фильтры").click();
  const brief = l(".marketBrief");
  if (await brief.locator(".briefNext").count()) {
    const compares = brief.getByRole("button", { name: "Сравнить с Альфой" });
    if (await compares.count()) {
      await compares.first().click();
      await l("dialog .productEvidence").first().waitFor();
      await close();
    }
    await brief
      .getByRole("button", { name: "Спросить агента" })
      .first()
      .click();
    assert.ok((await l("dialog input").inputValue()).length > 25);
    await close();
  }
  await visit("news");
  await l(".newsPage").waitFor();
  await photo("news-intel");
  if (await brief.locator(".briefHeader button").count()) {
    await brief.locator(".briefHeader button").click();
    assert.ok((await brief.locator(".briefStory").count()) > 1);
    const docs = brief.getByRole("button", { name: "Сборники банка" }).first();
    if (await docs.count()) {
      const bank = await docs
        .locator("xpath=ancestor::div[contains(@class,'briefStory')]")
        .locator(".briefMeta strong")
        .innerText();
      await docs.click();
      assert.equal(
        await page.getByLabel("Банк", { exact: true }).innerText(),
        bank,
      );
    }
  }
  await visit("products");
  await page.setViewportSize({ width: 375, height: 815 });
  await rows.first().waitFor();
  await choose(page, "Банк", "Т-Банк");
  await l('[data-family="account"] [data-bank="tbank"] button').click();
  await l("dialog .productEvidence").first().waitFor();
  await close();
  assert.deepEqual(errors, []);
  console.log(
    "Продукты",
    count,
    "типов, фильтры, карточки РКО и выводы агента OK",
  );
} catch (error) {
  await photo("products-error");
  throw error;
} finally {
  await browser.close();
}
