import { choose } from "./select-helper.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ reducedMotion: "reduce" });
const errs = [];
page.on("pageerror", (e) => errs.push(e.message));
try {
  await page.goto("http://127.0.0.1:8731/#overview");
  await page.locator("button.costLine").first().waitFor({ timeout: 8000 });
  const menu = page.getByRole("button", { name: "Разделы", exact: true });
  async function visit(name) {
    if (await menu.isVisible()) await menu.click();
    await page.locator("nav").getByRole("link", { name, exact: true }).click();
    await page
      .getByRole("heading", {
        name: name === "Обзор" ? "Обзор рынка" : name,
        level: 1,
        exact: true,
      })
      .waitFor({ timeout: 4000 });
    await page.locator("main section").first().waitFor();
    if (name === "Портреты") await page.locator(".breakdown").waitFor();
    if (name === "База знаний")
      await page.locator(".knowledgeRow").first().waitFor();
    if (name === "Матрица") await page.locator(".baseline").waitFor();
    if (name === "Обзор")
      await page.locator("button.costLine").first().waitFor();
  }
  for (const [width, height] of [
    [1440, 970],
    [375, 812],
    [844, 390],
    [1152, 760],
  ]) {
    await page.setViewportSize({ width, height });
    if (width === 375) {
      await menu.click();
      await page.keyboard.press("Escape");
      assert.equal(await menu.getAttribute("aria-expanded"), "false");
    }
    for (const name of [
      "Обзор",
      "Портреты",
      "База знаний",
      "Матрица",
      "Проверка",
      "Источники",
      "Изменения",
      "Продукты",
      "Новости",
      "Сборники",
    ]) {
      await visit(name);
      assert.equal(await page.locator("select").count(), 0);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      );
      if (name === "Портреты" && width === 375) {
        const clipped = await page
          .locator(".portraits .scroll")
          .evaluate((el) => el.scrollWidth - el.clientWidth);
        if (clipped > 1) errs.push(["portrait table", clipped]);
      }
      if (overflow > 1) errs.push([name, width, overflow]);
      if (width !== 844)
        await page.screenshot({
          path: "/tmp/ux-" + width + "-" + name + ".png",
        });
    }
    console.log(width, errs);
  }
  await visit("Обзор");
  await choose(page, "Портрет клиента", "ИП · 1 400 000 ₽ · 10 платежей");
  await page.locator("button.costLine").filter({ hasText: "Точка" }).click();
  await page.locator(".breakdown").waitFor();
  assert.equal(await page.getByLabel("ИП себе, ₽").inputValue(), "464000");
  assert.equal(
    await page.getByText("Портреты из анализа", { exact: false }).count(),
    0,
  );
  assert.deepEqual(errs, []);
} finally {
  await browser.close();
}
