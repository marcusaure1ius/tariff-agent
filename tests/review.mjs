import assert from "node:assert/strict";
import { chromium } from "playwright";
import { choose } from "./select-helper.mjs";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const p = await browser.newPage({
  reducedMotion: "reduce",
  viewport: { width: 1440, height: 960 },
});
p.setDefaultTimeout(7500);
const writes = [],
  errors = [];
p.on("pageerror", (e) => errors.push(e.message));
// Inspect outgoing decisions without approving anything in the analyst's database.
await p.route("**/api/**", async (route) => {
  const r = route.request();
  if (r.method() === "GET") return route.continue();
  writes.push({ path: new URL(r.url()).pathname, body: r.postDataJSON() });
  return route.fulfill({ json: { ok: true } });
});
const button = (name) =>
  p.getByRole("button", { name, exact: true }).first().click();
const lines = p.locator(".reviewItem");
const field = (name) => p.locator('dialog [name="' + name + '"]');
const search = p.getByLabel("Поиск", { exact: true });
try {
  await p.goto("http://127.0.0.1:8731/#review");
  await button("Все предварительные строки");
  await lines.first().waitFor();
  const counts = await p
    .locator(".reviewTabs span")
    .evaluateAll((els) =>
      els.map((e) => Number(e.textContent.replace(/\s/g, ""))),
    );
  assert.equal(
    counts[0],
    counts.slice(1).reduce((a, b) => a + b, 0),
  );
  await p
    .locator(".reviewList .spread button")
    .filter({ hasText: "Разбор документов" })
    .first()
    .click();
  await p.getByText("Остаток лимита").waitFor();
  await button("Вернуться к проверке");
  await button("Следующая страница");
  assert.match(
    await p.locator(".reviewPaging span").first().innerText(),
    /31–60/,
  );
  await search.fill("несуществующий запрос");
  await p.getByText("По этим фильтрам условий нет.").waitFor();
  await button("Сбросить фильтры");
  await choose(p, "Банк", "Озон Банк");
  await search.fill("ведение счета");
  const zero = lines
    .filter({ has: p.locator(".reviewRate", { hasText: /^0 / }) })
    .first();
  await zero.click();
  assert.equal(await field("amount").inputValue(), "0");
  assert.equal(await field("unit").inputValue(), "₽/мес.");
  await button("Отклонить");
  await button("Отмена");
  assert.equal(writes.length, 0);
  await button("Подтвердить сопоставление");
  await p.locator("dialog").waitFor({ state: "hidden" });
  assert.match(writes[0].path, /^\/api\/approve\//);
  assert.equal(writes[0].body.amount, 0);
  assert.equal(await search.inputValue(), "ведение счета");
  await button("Сбросить фильтры");
  await choose(p, "Банк", "Альфа-Банк");
  await lines.filter({ hasText: "По диапазонам" }).first().click();
  const tiers = p.locator(".reviewTier");
  const original = await tiers.count();
  assert.ok(original > 0);
  await button("Добавить диапазон");
  await tiers.last().getByLabel("От", { exact: true }).fill("100");
  await tiers.last().getByLabel("До", { exact: true }).fill("50");
  await button("Подтвердить сопоставление");
  await p.getByText(/Нижняя граница больше/).waitFor();
  assert.equal(writes.length, 1);
  await tiers.last().getByRole("button", { name: "Убрать диапазон" }).click();
  await button("Подтвердить сопоставление");
  await p.locator("dialog").waitFor({ state: "hidden" });
  assert.equal(writes[1].body.tiers.length, original);
  await p.locator(".reviewTabs button").last().click();
  await lines.first().click();
  await button("Отклонить");
  await button("Да, отклонить");
  await p.locator("dialog").waitFor({ state: "hidden" });
  assert.equal(writes.length, 3);
  assert.equal(writes[2].body.action, "reject");
  await p.emulateMedia({ colorScheme: "dark" });
  await p.addStyleTag({ content: "html {font-size: 24px}" });
  for (const [width, height] of [
    [375, 812],
    [844, 390],
    [1152, 760],
  ]) {
    await p.setViewportSize({ width, height });
    assert.ok(await p.evaluate(() => document.body.scrollWidth <= innerWidth));
    await lines.first().click();
    assert.ok(
      await p.locator("dialog").evaluate((d) => d.scrollWidth <= d.clientWidth),
    );
    await p.keyboard.press("Escape");
  }
  assert.deepEqual(errors, []);
  console.log("Проверка условий, фильтры, диапазоны и решения OK", counts);
} finally {
  await browser.close();
}
