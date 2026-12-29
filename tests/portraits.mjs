import { choose } from "./select-helper.mjs";
import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 1090 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.setDefaultTimeout(9000);
try {
  await page.goto("http://127.0.0.1:8731/#profiles");
  const table = page.locator(".profileTable");
  await table.waitFor();
  assert.equal(await table.locator("thead th").count(), 10);
  assert.equal(
    await table
      .locator("tbody tr")
      .first()
      .locator("td[data-title] button")
      .count(),
    8,
  );
  assert.match(
    await table.locator("tbody tr").first().innerText(),
    /предварительно/i,
  );
  assert.match(
    await table.locator("tbody tr").first().innerText(),
    /Быстрое развитие/,
  );
  await page.screenshot({ path: "/tmp/ta-portrait-matrix.png" });
  const tab = (name) => page.getByRole("button", { name, exact: true }).click();
  await tab("Симулятор");
  await page.getByLabel("Плата за пакет, ₽", { exact: true }).fill("1490");
  await page
    .locator(".simResults tbody tr")
    .first()
    .filter({ hasText: /-500/ })
    .waitFor();
  assert.equal(await page.locator(".simResults tbody tr").count(), 12);
  await tab("Динамика");
  await page.getByLabel("Динамика портрета").waitFor();
  await tab("Сравнение");
  await choose(page, "Банки в сравнении", "Все банки");
  assert.equal(await table.locator("thead th").count(), 12);
  await choose(page, "Банки в сравнении", "С расчётом");
  await choose(page, "Подбор пакета", "По цене");
  await page.locator(".reconcile").waitFor();
  await page.screenshot({ path: "/tmp/ta-profiles.png" });
  assert.equal(await table.locator("tbody tr").count(), 6);
  assert.match(await table.locator("tbody tr").first().innerText(), /903/);
  assert.match(
    await table.locator("tbody tr").nth(1).innerText(),
    /Быстрое развитие/,
  );
  assert.match(
    await table.locator("tbody tr").nth(2).innerText(),
    /Альфа-платежи/,
  );
  await choose(page, "Базовый пакет портрета", "Ноль за обслуживание");
  const own = page.getByLabel("ИП себе, ₽");
  await own.fill("100000");
  await page.locator(".breakdown tfoot").filter({ hasText: "429" }).waitFor();
  await page.getByText("Сбросить параметры").click();
  await table.locator("tbody tr").nth(1).locator("td").first().click();
  assert.equal(await own.inputValue(), "281000");
  await table.locator("tbody tr").nth(2).locator("td").first().click();
  assert.equal(await own.inputValue(), "464000");
  await choose(
    page,
    "Базовый пакет портрета",
    "Быстрое развитие + Альфа-платежи",
  );
  await choose(page, "Пакет конкурента", "Можно всё");
  await page.locator(".breakdown").waitFor();
  await page
    .getByRole("button", { name: "Юридические лица", exact: true })
    .click();
  assert.equal(await own.count(), 0);
  await choose(page, "Банк для портрета", "Т-Банк");
  await page.locator(".breakdown th").filter({ hasText: "Т-Банк" }).waitFor();
  await page.reload();
  await page.locator(".breakdown").waitFor();
  assert.equal(
    await page.getByLabel("Банк для портрета").innerText(),
    "Т-Банк",
  );
  assert.equal(
    await page.getByLabel("Базовый пакет портрета").innerText(),
    "Быстрое развитие + Альфа-платежи",
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: "/tmp/ta-profilesMobile.png" });
  assert.equal(
    await page.evaluate(() => document.body.scrollWidth > innerWidth),
    false,
  );
  await page.getByRole("button", { name: "Разделы", exact: true }).click();
  await page.getByRole("link", { name: "База знаний" }).click();
  await choose(page, "Группа услуг", "Переводы физлицам");
  await choose(page, "Банк в базе", "Точка");
  assert.equal(await page.locator(".knowledgeRow").count(), 6);
  await page.locator(".knowledgeRow summary").first().click();
  assert.ok(
    (
      await page.locator(".knowledgeRow[open] a").first().getAttribute("href")
    ).includes("#page=4"),
  );
  assert.equal(
    await page.evaluate(() => document.body.scrollWidth > innerWidth),
    false,
  );
  await page.setViewportSize({ width: 1440, height: 1040 });
  await choose(page, "Банк в базе", "Все банки");
  await page.locator(".watch summary").click();
  await page.screenshot({ path: "/tmp/ta-knowledge.png" });
  await page.getByRole("button", { name: "На проверке", exact: true }).click();
  assert.ok(await page.locator(".knowledgeRow").count());
  await page.getByRole("button", { name: "Сверенные ставки" }).click();
  await choose(page, "Группа услуг", "Все группы");
  assert.ok(await page.locator(".knowledgeRow").count());
  // Only the test browser sees this event. Never write fixtures to the working database.
  await page.route("**/api/state?view=desk", async (route) => {
    const response = await route.fetch();
    const db = await response.json();
    db.alerts = [
      {
        type: "profile",
        profile: "ip2",
        title: "ИП · 1 400 000 ₽ · 80% базы",
        bank: "tochka",
        plan: "Развитие",
        before: 3500,
        total: 4200,
        groups: ["Обслуживание счёта"],
        docs: [],
        beforeDocs: [],
      },
    ];
    await route.fulfill({ response, json: db });
  });
  await page.goto("http://127.0.0.1:8731/#overview");
  await page.reload();
  await page
    .locator(".alertRow button")
    .filter({ hasText: "Развитие" })
    .click();
  await page.locator(".breakdown").waitFor();
  assert.equal(
    await page.getByLabel("Пакет конкурента").innerText(),
    "Развитие",
  );
  assert.equal(await own.inputValue(), "464000");
  console.log("Портреты и база знаний", errors);
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
