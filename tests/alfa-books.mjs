import assert from "node:assert/strict";

// The receipt checks and PDF parser are exercised in Python. These deliberately
// synthetic rows test the distinction between references and verified prices.
export async function checkBookGaps(page) {
  const date = page.locator("#rates input[type=date]");
  const old = await date.inputValue();
  const viewport = page.viewportSize();
  const common = {
    doc: "sample",
    loc: "Стр. 7",
    rule: "Стр. 4",
    quote: "Цена из контрольного примера",
    source: "https://example.org/qa/sample.pdf",
    observed: "2026-12-30T12:00:00+03:00",
    edition: "2026-11-13",
    kind: "alfaBook",
    service: "monthly",
    unit: "₽/мес.",
    comparable: false,
    conditions: [{ loc: "Стр. 4", quote: "Условие из контрольного примера" }],
  };
  const monthly = [
    {
      ...common,
      plan: "Условный пакет",
      amount: 990,
      waiver: { metric: "monthlyIncomingAtMost", amount: 0, atMost: 1000000 },
    },
    {
      ...common,
      plan: "Без платы",
      amount: 0,
      qualifier: "Отдельная комиссия за зачисления",
    },
    {
      ...common,
      plan: "Особый пакет",
      amount: 9999,
      restricted: true,
      serviceScope: "Нужно решение банка.",
    },
  ];
  const payment = [
    {
      ...common,
      plan: "Без периода",
      unit: "₽/платёж",
      service: "payment",
      amount: 90,
      counterUnclear: true,
      limit: 500,
    },
  ];
  await page.route(
    "**/api/compare",
    (route) =>
      route.fulfill({
        json: {
          asOf: route.request().postDataJSON().as_of,
          rows: [],
          issues: [],
          missing: {},
          zones: [],
          references: { alfa: { monthly, payment } },
        },
      }),
    { times: 1 },
  );
  await date.fill(old === "2027-01-17" ? "2027-01-18" : "2027-01-17");
  const toggle = page.getByRole("checkbox", {
    name: "Показать справочные цены",
  });
  await toggle.check();
  const cell = page.locator("table.matrix .referencePreview");
  await cell.waitFor();
  const body = await cell.innerText();
  assert.match(body, /0 или 990 ₽/u);
  assert.match(body, /до 1\s*000\s*000 ₽/u);
  assert.match(body, /Отдельная комиссия/);
  assert.doesNotMatch(body, /Особый пакет|Без периода/);
  assert.equal(
    await page.locator("table.matrix td button:not(.gapButton)").count(),
    0,
  );
  await page.setViewportSize({ width: 320, height: 820 });
  try {
    await cell.click();
    const section = page.locator("dialog[open] .publicPackages");
    await section.waitFor();
    assert.equal(await section.locator(".sourceContext").count(), 3);
    const restricted = section
      .locator("details.sourceContext")
      .filter({ hasText: "Особый пакет" });
    await restricted.locator(":scope > summary").click();
    assert.match(await restricted.innerText(), /По решению банка/);
    await restricted.locator(".bookPassages summary").click();
    assert.equal(
      await restricted.locator(".bookPassages a").last().getAttribute("href"),
      "/api/file/sample#page=4",
    );
    assert.match(
      await restricted.innerText(),
      /Условие из контрольного примера/,
    );
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    assert(
      await section.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
    await page.keyboard.press("Escape");
    await section.waitFor({ state: "hidden" });
    await page
      .locator("table.matrix .gapButton")
      .filter({ hasText: "В сборнике" })
      .click();
    await section.locator("details.sourceContext > summary").click();
    const period = await section.innerText();
    assert.match(period, /период не подтверждён/);
    assert.doesNotMatch(period, /в месяц/);
    await page.keyboard.press("Escape");
    await section.waitFor({ state: "hidden" });
  } finally {
    await page.setViewportSize(viewport);
  }
  await toggle.uncheck();
  await date.fill(old);
  await cell.waitFor({ state: "hidden" });
  console.log(
    "Сборники · нулевая плата, порог, особые условия и ссылки на страницы OK",
  );
}
