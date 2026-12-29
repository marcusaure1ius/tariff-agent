import { chromium } from "playwright";
import assert from "node:assert/strict";
import { choose } from "./select-helper.mjs";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.setDefaultTimeout(5000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const control = (label) => page.getByLabel(label, { exact: true });
const dialog = page.locator("dialog[open]");
const close = async () => {
  await dialog.getByRole("button", { name: "Закрыть", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
};
const field = (name) =>
  page.locator("dialog form").evaluate((f, n) => new FormData(f).get(n), name);
const visit = async (key) => page.goto("http://127.0.0.1:8731/#" + key);
try {
  await visit("overview");
  await control("Портрет клиента").click();
  await page.getByRole("option").first().waitFor();
  await page.screenshot({ path: "/tmp/ta-alfa-menu.png" });
  assert.equal(await page.locator(".sectionIcon").count(), 11);
  assert.ok(
    await page
      .locator(".sectionIcon")
      .evaluateAll((icons) => icons.every((i) => i.naturalWidth === 24)),
  );
  await page.keyboard.press("Escape");
  await visit("matrix");
  await page.locator(".matrix .tag, .matrix td button").first().waitFor();
  await choose(page, "Пакет · Т-Банк", "Простой");
  await choose(page, "Пакет · Т-Банк", "Все пакеты");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await visit("docs");
    await page.getByRole("button", { name: "Загрузить файл" }).click();
    assert.equal(await field("segment"), "");
    await choose(page, "Сегмент", "ИП");
    assert.equal(await field("segment"), "ИП");
    await close();
    await visit("sources");
    await page.getByRole("button", { name: "Добавить источник" }).click();
    await choose(page, "Тип источника", "Прямая ссылка на документ");
    assert.equal(await field("kind"), "file");
    await close();
    await visit("review");
    await page.locator("main .line").first().click();
    await choose(page, "Сегмент", "ЮЛ");
    await choose(page, "Категория", "Эквайринг");
    assert.equal(await field("segment"), "ЮЛ");
    assert.equal(await field("category"), "acquiring");
    await control("Услуга").click();
    await dialog.getByPlaceholder("Поиск", { exact: true }).fill("ведение");
    await page.getByRole("option", { name: "Ведение счёта" }).click();
    await page.locator(".radarOption").first().waitFor({ state: "hidden" });
    await close();
    console.log("Поля форм", width, "OK");
  }
  assert.deepEqual(errors, []);
} catch (e) {
  await page.screenshot({ path: "/tmp/ta-selerr.png" });
  console.log(errors);
  throw e;
} finally {
  await browser.close();
}
