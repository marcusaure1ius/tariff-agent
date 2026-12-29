import { chromium } from "playwright";
import assert from "node:assert/strict";
import { choose } from "./select-helper.mjs";

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({
  reducedMotion: "reduce",
  timezoneId: "America/Los_Angeles",
});
page.setDefaultTimeout(4500);
const errors = [];
page.on("pageerror", (err) => errors.push(err.message));
const rows = [
  ["Сегодня", "2026-12-13T21:00:00Z", "sber", "product"],
  ["Вчера", "2026-12-13T20:59:59Z", "tbank", "tariff"],
  ["Начало недели", "2026-12-07T21:00:00Z", "alfa", "tariff"],
  ["Конец дня", "2026-12-07T20:59:59Z", "sber", "product"],
  ["Начало дня", "2026-12-06T21:00:00Z", "tbank", "product"],
  ["Прошлый месяц", "2026-11-14T20:59:59Z", "sber", "product"],
  ["Без даты", "2026-12-13T21:00:00Z", "sber", "product", true],
  ["Обзор СМИ", "2026-12-13T21:00:00Z", "", "review"],
];
await page.route("**/api/state?view=desk", async (route) => {
  const response = await route.fetch();
  const data = await response.json();
  data.today = "2026-12-14";
  data.news = rows.map(([title, date, bank, topic, undated], id) => ({
    title,
    bank,
    topic,
    source: data.banks[bank]?.[0] || "ТАСС",
    date,
    observed: date,
    undated,
    id: String(id),
  }));
  await route.fulfill({ response, json: data });
});
const group = page.getByRole("group", { name: "Фильтры новостей" });
const period = group.getByLabel("Дата публикации", { exact: true });
const quick = (name) =>
  group.getByRole("button", { name, exact: true }).click();
const option = (name) =>
  page.getByRole("option", { name, exact: true }).click();
const day = (n) =>
  page.locator("td[data-date]").getByText(String(n), { exact: true }).click();
async function expected(...ids) {
  assert.deepEqual(
    await page.locator(".newsPage article b").allTextContents(),
    ids.map((i) => rows[i][0]),
  );
  assert.equal(
    await page.locator(".newsCount").textContent(),
    "Найдено " + ids.length,
  );
}
try {
  await page.clock.setFixedTime(new Date("2026-12-14T14:00:00Z"));
  await page.goto("http://127.0.0.1:8731/#news");
  await group.waitFor();
  await expected(0, 1, 2, 3, 4, 5, 6);
  await quick("Сегодня");
  await expected(0);
  await quick("7 дней");
  await expected(0, 1, 2);
  await quick("30 дней");
  await expected(0, 1, 2, 3, 4);
  await group.getByLabel("Банки", { exact: true }).click();
  await option("Т-Банк");
  await expected(1, 4);
  await option("Сбер");
  await page.keyboard.press("Escape");
  await expected(0, 1, 3, 4);
  await choose(page, "Тематика", "Тарифы");
  await expected(1);
  await quick("Сегодня");
  await expected();
  await page.getByText(/Посмотреть всю ленту/).click();
  await expected(0, 1, 2, 3, 4, 5, 6, 7);
  await quick("Сбросить");
  await period.click();
  await day(7);
  await day(7);
  await page.locator("td[data-date]").first().waitFor({ state: "hidden" });
  await expected(3, 4);
  assert.equal(await period.inputValue(), "07.12.2026 – 07.12.2026");
  await period.click();
  await day(5);
  await page.keyboard.press("Escape");
  await expected(3, 4);
  assert.equal(await period.inputValue(), "07.12.2026 – 07.12.2026");
  await quick("Сбросить");
  assert.equal(await period.inputValue(), "");
  await period.pressSequentially("0712202608122026");
  await expected(2, 3, 4);
  await page.locator(".newsPeriod button").click();
  await page.locator("td[data-date]").first().waitFor({ state: "hidden" });
  assert.equal(await period.inputValue(), "");
  await expected(0, 1, 2, 3, 4, 5, 6);
  await page.setViewportSize({ width: 375, height: 815 });
  await period.click();
  await day(7);
  await day(8);
  await page.getByRole("button", { name: "Выбрать", exact: true }).click();
  await expected(2, 3, 4);
  await group.getByLabel("Банки", { exact: true }).click();
  await option("Т-Банк");
  await option("Сбер");
  await page.getByRole("button", { name: "Применить", exact: true }).click();
  await expected(3, 4);
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 815 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  }
  await quick("Сбросить");
  await expected(0, 1, 2, 3, 4, 5, 6);
  await page.goto("http://127.0.0.1:8731/#overview");
  await page.getByRole("button", { name: "Все новости" }).waitFor();
  assert.equal(await group.count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "Периоды МСК, границы суток, несколько банков, тема, сброс, календарь и обзор OK",
  );
} catch (error) {
  await page.screenshot({ path: "/tmp/ta-filter-error.png" });
  console.log(await group.innerText().catch(() => ""));
  throw error;
} finally {
  await browser.close();
}
