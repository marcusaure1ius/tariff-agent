import { choose } from "./select-helper.mjs";
import { chromium } from "playwright";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1010 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.setDefaultTimeout(8000);
async function sectionLink(name) {
  const menu = page.getByRole("button", { name: "Разделы", exact: true });
  if (await menu.isVisible()) await menu.click();
  await page.locator("nav").getByText(name).click();
}
try {
  await page.goto("http://127.0.0.1:8731", { waitUntil: "networkidle" });
  console.log((await page.locator("body").innerText()).slice(0, 200), errors);
  if (await page.getByRole("button", { name: /^\d+(?:\.\d+)+ ·/ }).count())
    throw Error("Номер пункта вместо пакета");
  await page.screenshot({ path: "/tmp/ta-desktop.png" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: "/tmp/ta-mobile.png" });
  if (
    (await page.getByLabel("Режим данных").count()) ||
    (await page.getByText("Демо-данные").count())
  )
    throw Error("Остался выбор режима");
  await page.getByText("Спросить агента").click();
  await page.locator("dialog input").first().waitFor();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 1280, height: 890 });
  await page.waitForTimeout(500);
  await page.screenshot({ path: "/tmp/ta-live.png" });
  await sectionLink("Матрица");
  await page.locator(".baseline").waitFor();
  await page
    .getByRole("button", { name: "Сбросить", exact: true })
    .first()
    .click();
  await choose(page, "Конкурент", "Т-Банк");
  const offer = page.locator('.offer[data-bank="tbank"][data-plan="Простой"]');
  await offer.filter({ hasText: "-63" }).waitFor();
  await offer.locator("button").click();
  const url = await offer.locator("a").first().getAttribute("href");
  if (
    !url.includes("#page=3") ||
    !(await page.request.get(new URL(url, page.url()).href)).ok()
  )
    throw Error("Нет PDF");
  await page.screenshot({ path: "/tmp/ta-scenario.png" });
  await page.getByLabel("Внешние платежи, шт.").fill("3");
  await offer.filter({ hasText: "+637" }).waitFor();
  await choose(page, "Пакет Альфа-Банка", "Быстрое развитие");
  await offer.locator(".cheaper").waitFor();
  await page.reload({ waitUntil: "networkidle" });
  await page
    .locator(".baseline")
    .filter({ hasText: "Быстрое развитие" })
    .waitFor();
  await page
    .getByRole("button", { name: "Сбросить", exact: true })
    .first()
    .click();
  await page
    .locator(".baseline")
    .filter({ hasText: "Ноль за обслуживание" })
    .waitFor();
  await page.locator(".pendingChoice input").check();
  await page.locator(".matrix .tag.amber").first().click();
  await page.getByText("Проверка условия", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await page.screenshot({ path: "/tmp/ta-matrix.png" });
  await sectionLink("Обзор");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".priceRow.rate").first().click();
  await page.getByText("Открыть документ").waitFor();
  await page.keyboard.press("Escape");
  for (const section of [
    "Матрица",
    "Проверка",
    "Продукты",
    "Сборники",
    "Новости",
    "Источники",
    "Изменения",
    "Обзор",
  ]) {
    await sectionLink(section);
    await page.waitForTimeout(120);
    if (await page.evaluate(() => document.body.scrollWidth > innerWidth))
      throw Error("Overflow " + section);
  }
  await sectionLink("Сборники");
  await page.locator(".supplements > summary").click();
  await page.locator(".supplements summary").filter({ hasText: "ПСБ" }).click();
  await page.getByText(/Ноль Плюс Зачисление/).waitFor();
  await page.locator(".line").first().click();
  await page.getByText("Добавить условие из текста").click();
  await page.locator("dialog pre").filter({ hasText: /./ }).waitFor();
  await page.locator("textarea").first().fill("Ведение счёта");

  await page.keyboard.press("Escape");
  await page.locator(".schedule").click();
  await page.getByRole("button", { name: "Пн" }).click();
  await page.keyboard.press("Escape");
  console.log("Errors", errors);
  if (errors.length) throw Error("Browser errors");
} finally {
  await browser.close();
}
