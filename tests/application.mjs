import { choose } from "./select-helper.mjs";
import { checkBookGaps } from "./alfa-books.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

import { restoreEvidence } from "../src/rateAreas.js";
import {
  pick as pickPortrait,
  compare as comparePortrait,
  fit,
  minimum,
} from "../src/portraitModel.js";

const incompleteFee = {
  bank: "alfa",
  plan: "Частичная",
  total: 1,
  paid: [],
  missingFee: "Отдельная комиссия",
  access: "new",
};
const fullFee = {
  bank: "alfa",
  plan: "Полная",
  total: 200,
  paid: ["cash"],
  access: "all",
};
for (const mode of [fit, minimum]) {
  assert.equal(
    pickPortrait([incompleteFee, fullFee], "alfa", mode, "new"),
    fullFee,
  );
  assert.equal(pickPortrait([incompleteFee], "alfa", mode), undefined);
}
assert.equal(
  pickPortrait([incompleteFee, fullFee], "alfa", incompleteFee.plan),
  undefined,
);

const profile = { id: "ip0" };
const liveBase = { ...fullFee, profile: profile.id };
const provisional = {
  ...liveBase,
  bank: "sber",
  paid: [],
  total: 1,
  estimate: true,
  plan: "Предварительный",
};
const checked = { ...liveBase, bank: "tbank", total: 300 };
for (const mode of [fit, minimum]) {
  const table = comparePortrait(
    profile,
    [liveBase, provisional, checked],
    ["alfa", "sber", "tbank"],
    "",
    mode,
  );
  assert.equal(table.offers.sber, provisional);
  assert.equal(table.best, checked);
  assert.equal(table.count, 2);
  assert.equal(table.rank, 1);
  assert.equal(table.gap, -100);
  const single = comparePortrait(
    profile,
    [liveBase, provisional],
    ["alfa", "sber"],
    "",
    mode,
  );
  assert.equal(single.best, undefined);
  assert.equal(single.rank, null);
  assert.equal(single.gap, null);
  const verified = { ...checked, bank: "sber" };
  assert.equal(pickPortrait([provisional, verified], "sber", mode), verified);
  assert.equal(
    pickPortrait([provisional, verified], "sber", provisional.plan),
    provisional,
  );
}

// Shared text never overrides a region's price, document or filter metadata.
const legacy = { rows: [{ region: "Уфа" }] };
assert.equal(restoreEvidence(legacy), legacy);
const reference = { quote: "Пункт 2", loc: "2.1" };
const packed = {
  clauses: [reference],
  rows: [{ clauseRef: 0, region: "Уфа" }],
  docs: [{ id: 9, rows: [{ clauseRef: 0, region: "Омск" }] }],
};
assert.deepEqual(restoreEvidence(packed), {
  rows: [{ ...reference, region: "Уфа" }],
  docs: [{ id: 9, rows: [{ ...reference, region: "Омск" }] }],
});
assert.ok("clauseRef" in packed.docs[0].rows[0]);
for (const clauseRef of [null, -1, 1, "0", 0.5])
  assert.throws(
    () => restoreEvidence({ clauses: [reference], rows: [{ clauseRef }] }),
    /не загрузилась/,
  );

const originalRow = {
  id: "row",
  approved: true,
  region: "Псков",
  amount: 100,
  clauseRef: 0,
};
const morning = {
  rowLayout: "desk-v2",
  alerts: ["актуально"],
  digest: { history: [] },
  clauses: [reference],
  rows: [
    {
      ...originalRow,
      doc: "f",
      bank: "vtb",
      digest: "sum",
      observed: "when",
      sourceType: "book",
      source: "url",
    },
  ],
  docs: [{ id: "f", rows: [0, { id: "extra" }] }],
};
const view = restoreEvidence(morning);
assert.deepEqual(view.docs[0].rows, [
  { id: "row", approved: true, region: "Псков", amount: 100, ...reference },
  { id: "extra" },
]);
assert.ok(!("rowLayout" in view) && view.rows[0].bank === "vtb");
assert.equal(morning.docs[0].rows[0], 0);
assert.deepEqual(
  restoreEvidence({
    rowLayout: "desk-v2",
    rows: [{ id: "b", approved: true, doc: "dd" }],
    docs: [{ id: "dd", rows: [0] }],
  }).docs[0].rows[0],
  { id: "b", approved: true },
);
for (const wrong of [1, -1, 0.5, null, "0", false]) {
  assert.throws(
    () => restoreEvidence({ ...morning, docs: [{ id: "f", rows: [wrong] }] }),
    /не загрузилась/,
  );
}
assert.throws(
  () => restoreEvidence({ ...morning, docs: [{ id: "g", rows: [0] }] }),
  /не загрузилась/,
);
const url = process.env.RADAR_QA_URL;
const local = url === "http://127.0.0.1:18731";
const stage = url === "https://radar-test.aimolniya.ru";
const fixture = !local && !stage;
const live = local || stage;
if (fixture && !/^http:\/\/127\.0\.0\.1:\d+$/.test(url))
  throw Error("Только изолированный стенд");
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const context = await browser.newContext({
  viewport: { width: 1440, height: 920 },
  locale: "ru-RU",
});
context.setDefaultTimeout(9500);
const page = await context.newPage();
const errors = [];
const screenshots = process.env.PREVIEW || fixture;
page.on("pageerror", (error) => errors.push(error.message));
page.on("response", (r) => {
  if (fixture && r.headers()["x-radar-failure-probe"] === "matrix") return;
  if (r.status() >= 500)
    errors.push(new URL(r.url()).pathname + " " + r.status());
});
try {
  const build = await (
    await page.request.get(url + "/api/build", { maxRedirects: 0 })
  ).json();
  assert.equal(build.test, true);
  assert.equal(
    build.commit,
    live ? process.env.TEST_BUILD.slice(0, 12) : "browser-ci",
  );
  assert.equal((await page.request.get(url + "/api/state")).status(), 401);
  await page.goto(url, { waitUntil: "domcontentloaded" });
  assert.equal(new URL(page.url()).origin, url);
  await page
    .getByText(build.version + " · " + build.commit, { exact: true })
    .waitFor();
  const [user, password] = fixture
    ? ["radar", process.env.RADAR_QA_PASSWORD]
    : readFileSync(
        `.local/test-${local ? "local" : "stage"}/access.txt`,
        "utf8",
      ).split("\n");
  await page.locator("[name=username]").fill(user);
  await page.locator("[name=password]").fill(password);
  const request = page.waitForResponse((r) => r.url().endsWith("/api/login"));
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  assert.equal((await request).status(), 200);
  await page.locator("h1").filter({ hasText: "Обзор рынка" }).waitFor();
  if (fixture) {
    const bundles = await page
      .locator('script[src^="/assets/"], link[href^="/assets/"]')
      .evaluateAll((nodes) => nodes.map((node) => node.src || node.href));
    assert.ok(bundles.length > 2);
    for (const bundle of bundles) {
      assert.equal(new URL(bundle).origin, url);
      const asset = await page.request.head(bundle);
      assert.equal(asset.status(), 200);
      assert.match(
        asset.headers()["cache-control"],
        /^private, max-age=86400, immutable$/,
      );
      assert.match(asset.headers().vary, /Cookie/);
    }
    for (const path of ["/", "/api/build", "/api/state?view=desk"]) {
      const res = await page.request.get(url + path);
      assert.equal(res.status(), 200);
      assert.match(res.headers()["cache-control"], /no-store/);
    }
    // The overview must work even if a section file disappears during a deploy.
    const probe = await context.newPage();
    const requests = [];
    probe.on("request", (req) => requests.push(new URL(req.url()).pathname));
    const failedPath = "**/assets/Savings-*.js";
    await probe.route(failedPath, (route) => route.abort());
    await probe.goto(url);
    await probe.locator(".dailyFindings article").first().waitFor();
    assert.ok(
      !requests.some((path) =>
        /\/assets\/(Savings|NewsFilters|Research|Tasks|Portraits|Review|Products|AccountPanel|Indices)-.*\.js$/.test(
          path,
        ),
      ),
    );
    await probe.locator('a[href="#savings"]').click();
    const problem = probe
      .getByRole("alert")
      .filter({ hasText: "Не удалось загрузить раздел" });
    await problem.waitFor();
    await probe.unroute(failedPath);
    await probe.locator(".brand").click();
    await probe.locator(".dailyFindings article").first().waitFor();
    await probe.locator('a[href="#savings"]').click();
    await problem.getByRole("button", { name: "Обновить страницу" }).click();
    await probe.locator(".savTable").waitFor();
    await probe.locator('a[href="#profiles"]').click();
    const excluded = probe.locator(".portraitPage .priceSources");
    await excluded.waitFor();
    await probe.setViewportSize({ width: 320, height: 780 });
    const ownTransfer = probe.getByLabel("ИП себе, ₽");
    await ownTransfer.fill("464000");
    await probe.locator(".profileDraft").waitFor();
    assert(
      await probe
        .locator(".profileDraft")
        .evaluate(
          (el) =>
            el.getBoundingClientRect().right <= innerWidth &&
            el.scrollWidth <= el.clientWidth + 1 &&
            document.documentElement.scrollWidth <= innerWidth + 1,
        ),
    );
    await probe
      .getByRole("button", { name: "Сбросить параметры", exact: true })
      .click();
    await probe.locator(".profileDraft").waitFor({ state: "detached" });
    await excluded.locator("summary").click();
    const stalePlan = excluded.locator("li").filter({ hasText: "Бизнес Лайт" });
    await stalePlan.waitFor();
    assert.match(await stalePlan.innerText(), /Не удалось загрузить документ/);
    assert.equal(
      await stalePlan.locator("time").first().getAttribute("datetime"),
      "2026-12-15T09:00:00+03:00",
    );
    const oldLink = await stalePlan.locator("a").getAttribute("href");
    assert.match(oldLink, /^\/api\/file\//);
    assert.equal((await probe.request.get(url + oldLink)).status(), 200);
    assert(
      await probe.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    await stalePlan.getByRole("button", { name: "Проверки банка" }).click();
    await probe.waitForURL("**/#sources?bank=wb");
    await probe.locator("#source-wb").waitFor();
    const { checkPaymentOption } = await import("./payment-option.mjs");
    await checkPaymentOption(probe);
    await probe.close();
    // Show an operation that has not completed yet, independently of the last finished job.
    const running = await context.newPage();
    await running.setViewportSize({ width: 390, height: 840 });
    await running.route("**/api/overview/activity", (route) =>
      route.fulfill({
        json: {
          time: "2026-12-30T12:21:21+03:00",
          running: true,
          processor: { state: "ready" },
          agent: "local",
          pending: [
            {
              key: "tbank",
              phase: "collecting",
              since: "2026-12-30T12:06:35+03:00",
              detail: {
                step: 9,
                kind: "press",
                transport: "Chromium",
                seconds: 713,
              },
            },
          ],
        },
      }),
    );
    await running.goto(url);
    const step = running.locator(".monitor .captureStep");
    const line = "Шаг 9 · Пресс-центр · Браузер · 11 мин 53 с";
    await step.filter({ hasText: line }).waitFor();
    assert.equal(await step.innerText(), line);
    assert.match(await running.locator(".monitor h2").innerText(), /Т-Банк/);
    assert.ok(
      await running
        .locator(".monitor")
        .evaluate((e) => e.scrollWidth <= e.clientWidth + 1),
    );
    if (screenshots)
      await running
        .locator(".monitor")
        .screenshot({ path: ".local/reports/monitor-step.png" });
    await running.getByRole("button", { name: "Работа агента" }).click();
    await running
      .locator("dialog[open] .captureStep")
      .filter({ hasText: line })
      .waitFor();
    await running.close();
    const lead = page.locator(".dailyFindings article").first();
    await lead.waitFor();
    assert.equal(await lead.locator(".changeEditions a").count(), 2);
    for (const url of await lead
      .locator(".changeEditions a")
      .evaluateAll((links) => links.map((a) => a.getAttribute("href")))) {
      assert.match(url, /^\/api\/file\/[0-9a-f]{32}/);
    }
    await lead.locator(".findingRate").click();
    await page.locator("dialog[open] .changeEvidence").waitFor();
    await page.keyboard.press("Escape");
  }
  if (screenshots)
    await page.screenshot({ path: ".local/reports/overview.png" });
  if (fixture) {
    const digest = page.locator(".daily.digest");
    await digest.getByText("Впервые замечены ссылки в каталогах · 1").click();
    assert.equal(
      await digest.getByText("РЕКЛАМА", { exact: false }).count(),
      0,
    );
    assert.match(await digest.innerText(), /Овердрафт для ИП/);
    assert.doesNotMatch(await digest.innerText(), /Новое предложение/);
    await digest.locator(".discoveryLinks > summary").click();
    const monitor = page.locator(".monitor");
    await monitor.getByText("Тарифные материалы", { exact: true }).click();
    const dialog = page.locator("dialog[open]");
    await dialog
      .getByText(/материал не удалось загрузить или разобрать/)
      .waitFor();
    const sber = dialog.locator(".channelLine").filter({ hasText: "Сбер" });
    assert.match(
      await sber.innerText(),
      /Ошибок по реестру · 0.*По дополнительным ссылкам · 1/,
    );
    const tochka = dialog.locator(".channelLine").filter({ hasText: "Точка" });
    assert.match(await tochka.innerText(), /14 дек/);
    assert.match(await tochka.innerText(), /18 дек/);
    assert.match(await tochka.innerText(), /Сайт ограничил доступ · 1/);
    await page.keyboard.press("Escape");
    await monitor.getByText("Пресс-центры банков", { exact: true }).click();
    await dialog.getByText(/найдены только знакомые публикации/).waitFor();
    assert.match(
      await tochka.innerText(),
      /Открылись без ссылок на новости · 1/,
    );
    assert.match(await tochka.innerText(), /Без материалов/);
    await page.keyboard.press("Escape");
    await monitor.getByRole("button", { name: "Работа агента" }).click();
    await dialog.getByText("Фоновые проверки").waitFor();
    await dialog.getByText("Агент в приложении").waitFor();
    await page.keyboard.press("Escape");
  }
  if (fixture) {
    await page.locator('a[href="#indices"]').click();
    const stats = page.locator(".ixStats");
    const costIndex = stats.locator("strong").nth(1);
    await costIndex.filter({ hasText: /^95$/ }).waitFor();
    const field = (label) => page.getByLabel(label, { exact: true });
    const start = await field("Начало периода").inputValue();
    const end = await field("Конец периода").inputValue();
    assert.notEqual(start, end);
    assert.match(
      await page.locator(".ixDetail").innerText(),
      /Быстрое развитие/,
    );
    await field("Регион сравнения").fill("Казань");
    await page.getByRole("button", { name: "Фиксированный пакет" }).click();
    await costIndex.filter({ hasText: /^120$/ }).waitFor();
    assert.equal(await field("Регион сравнения").inputValue(), "Казань");
    assert.equal(await field("Начало периода").inputValue(), start);
    assert.equal(await field("Конец периода").inputValue(), end);
    assert.equal(await field("Портрет клиента").inputValue(), "ip0");
    await page.getByRole("button", { name: "Лучший пакет" }).click();
    await costIndex.filter({ hasText: /^95$/ }).waitFor();
    const pageLink = await page
      .locator(".ixDetail .ixLinks a")
      .first()
      .getAttribute("href");
    assert.match(pageLink, /^\/api\/file\/[a-f0-9]{32}#page=1$/);
    assert.equal((await page.request.get(url + pageLink)).status(), 200);
    await page.getByRole("button", { name: "Предыдущий день" }).click();
    await costIndex.filter({ hasText: /^100$/ }).waitFor();
    assert.equal(await field("Дата детализации").inputValue(), start);
    await page.getByRole("button", { name: "Следующий день" }).click();
    await costIndex.filter({ hasText: /^95$/ }).waitFor();
    await field("Группа сравнения").selectOption("key");
    await page.locator(".ixBanks tbody tr:nth-child(6)").waitFor();
    await page.getByRole("button", { name: "Индекс", exact: true }).click();
    await page.locator(".ixLegend").getByText(/Рынок/).waitFor();
    await page.screenshot({
      path: ".local/reports/indices.png",
      fullPage: true,
    });
    await page.locator(".ixResults .ixTo").click();
    await page.locator("table.matrix thead th:nth-child(7)").waitFor();
    assert.equal(await page.locator("table.matrix thead th").count(), 7);
    await page.locator(".ixMatrixSummary").waitFor();
    assert.match(
      await page.locator(".ixMatrixSummary").innerText(),
      /Медиана\s+1\s*000\s*₽/u,
    );
    assert.match(
      await page.locator(".ixMatrixSummary").innerText(),
      /Место Альфы\s+1 из 4/,
    );
    await page.locator("#rates .ixTo").click();
    await page.locator(".ixStats").waitFor();
    assert.equal(await field("Группа сравнения").inputValue(), "key");
    assert.equal(await field("Регион сравнения").inputValue(), "Казань");
    await field("Начало периода").fill(
      new Date(Date.parse(start) - 86400000).toISOString().slice(0, 10),
    );
    await costIndex.filter({ hasText: "—" }).waitFor();
    await field("Портрет клиента").selectOption("org4");
    await page.locator(".ixNoPlot").waitFor();
    assert.equal(
      await page.locator(".ixStats strong").first().innerText(),
      "—",
    );
    console.log("Индексы · 95, 120, документы, пробелы и переход к матрице OK");
  }
  if (fixture) {
    await page.route(
      "**/api/compare",
      (route) =>
        route.fulfill({
          status: 503,
          contentType: "text/plain",
          body: "Internal Server Error",
          headers: { "x-radar-failure-probe": "matrix" },
        }),
      { times: 1 },
    );
  }
  await page.locator('a[href="#matrix"]').click();
  await page.locator(".matrix").waitFor();
  if (fixture) {
    const retry = page.getByRole("button", {
      name: "Загрузить ставки ещё раз",
    });
    await retry.waitFor();
    const failure = await page.locator("#rates [role=alert]").innerText();
    assert.match(failure, /Сервис временно недоступен/);
    assert.doesNotMatch(
      await page.locator("#rates").innerText(),
      /нет сверенных ставок|Unexpected token|Internal Server Error/,
    );
    const limit = page.locator("#rates input[type=date]");
    const before = await limit.inputValue();
    await retry.click();
    await retry.waitFor({ state: "hidden" });
    assert.equal(await limit.inputValue(), before);
    const cell = page
      .locator("table.matrix tbody button")
      .filter({ hasText: "Эталон QA" });
    assert.match(await cell.innerText(), /791/);
    const anotherDay = before === "2026-02-17" ? "2026-02-18" : "2026-02-17";
    // Hold the dated query open, then return a successful but mistimed payload.
    let release;
    const hold = new Promise((resolve) => {
      release = resolve;
    });
    await page.route(
      "**/api/compare",
      async (route) => {
        await hold;
        await route.fulfill({
          status: 200,
          json: {
            asOf: before,
            rows: [],
            missing: {},
            references: {},
            issues: [],
            zones: [],
          },
        });
      },
      { times: 1 },
    );
    await limit.fill(anotherDay);
    const matrix = page.locator("table.matrix");
    try {
      assert.equal(await matrix.getAttribute("aria-busy"), "true");
      assert.equal(await matrix.getAttribute("data-as-of"), null);
      assert.equal(await cell.count(), 0);
    } finally {
      release();
    }
    await retry.waitFor();
    assert.match(
      await page.locator("#rates [role=alert]").innerText(),
      /другую дату/,
    );
    assert.equal(await cell.count(), 0);
    await limit.fill(before);
    await cell.waitFor();
    assert.equal(await matrix.getAttribute("data-as-of"), before);
    assert.match(await cell.innerText(), /791/);
    await cell.click();
    const detail = page.locator("dialog[open]");
    assert.match(await detail.innerText(), /2026-01-01/);
    assert.match(await detail.innerText(), /сборник имеет приоритет/);
    assert.match(await detail.innerText(), /Ведение счёта 777 руб/);
    assert.equal(
      await detail
        .locator("a")
        .filter({ hasText: "Источник расхождения" })
        .getAttribute("href"),
      "https://example.org/qa/page#table-1",
    );
    assert.match(
      await detail.locator("pre").first().innerText(),
      /Ведение счёта 791 руб/,
    );
    const link = await detail
      .locator('a[href^="/api/file/"]')
      .filter({ hasText: "Открыть документ" })
      .getAttribute("href");
    const rows = await (await page.request.get(url + "/api/tariffs")).json();
    const row = rows.find((r) => r.plan === "Эталон QA");
    assert.equal(row.amount, 791);
    assert.equal(row.source, "https://example.org/qa/rko.xlsx");
    assert.equal(row.start, "2026-01-01");
    assert.equal(link, "/api/file/" + row.doc + "#page=1");
    const proof = await (
      await page.request.get(url + "/api/evidence/" + row.doc + "/" + row.id)
    ).json();
    assert.equal(proof.locator, row.loc);
    assert.equal(proof.quote, row.quote);
    assert.equal(proof.source, row.source);
    assert.equal(proof.digest.length, 64);
    assert.equal(
      await detail.getByText("На сайте банка").getAttribute("href"),
      row.source,
    );
    const original = await page.request.get(url + link);
    assert.equal(original.status(), 200);
    assert.match(await original.text(), /Ведение счёта 791 руб/);
    console.log("RADAR_PROOF playwright rko 791");
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("table.matrix thead th").count(), 6);
    await page
      .locator("table.matrix .gapButton")
      .filter({ hasText: "Сбой загрузки" })
      .first()
      .click();
    await detail.getByText("Почему нет ставки").waitFor();
    await detail.getByText(/Последняя попытка/).waitFor();
    await page.keyboard.press("Escape");
    await choose(page, "Банки в матрице", "Все банки");
    assert.equal(await page.locator("table.matrix thead th").count(), 21);
    await page.screenshot({ path: ".local/reports/matrix-all.png" });
    await choose(page, "Банки в матрице", "Альфа и 4 банка");
    const reference = page
      .locator("table.matrix .gapButton")
      .filter({ hasText: "В калькуляторе" });
    const showPrices = page.getByRole("checkbox", {
      name: "Показать справочные цены",
    });
    const info = page.locator(
      "table.matrix button.gapButton .referencePreview",
    );
    const verifiedPrices = page.locator(
      "table.matrix td button:not(.gapButton)",
    );
    await reference.first().waitFor();
    assert.equal(await showPrices.isChecked(), false);
    const pricesBefore = await verifiedPrices.allTextContents();
    assert.equal(await info.count(), 0);
    await showPrices.check();
    const example = info.filter({ hasText: "Простой" });
    await example.waitFor();
    assert.match(await example.textContent(), /Калькулятор · Москва · (ИП|ЮЛ)/);
    assert.match(await example.textContent(), /Без сравнения/);
    assert.match(await example.textContent(), /49 ₽\/платёж/);
    assert.equal(await example.locator(".referenceLine").count(), 3);
    assert.deepEqual(await verifiedPrices.allTextContents(), pricesBefore);
    await page.screenshot({ path: ".local/reports/matrix-prices.png" });
    await example.click();
    await detail.locator("summary").filter({ hasText: "Простой · 49" }).click();
    await detail
      .locator("details[open] pre")
      .filter({ hasText: /49 ₽ 29 ₽ 19 ₽/ })
      .waitFor();
    await detail.getByText(/В сравнении они не участвуют/).waitFor();
    await page.keyboard.press("Escape");
    const asOf = page.locator("#rates input[type=date]");
    const regional = page
      .locator("table.matrix tbody button")
      .filter({ hasText: "Тариф по региону" });
    const setArea = (city) => choose(page, "Все регионы", city);
    await asOf.fill("2027-01-14");
    await regional.filter({ hasText: "30 ₽" }).waitFor();
    assert.equal(await info.count(), 0);
    await page.getByText("Для выбранных условий нет справочных цен.").waitFor();
    await showPrices.uncheck();
    await setArea("Казань");
    await regional.filter({ hasText: "30 ₽" }).waitFor();
    await asOf.fill("2027-01-15");
    await regional.filter({ hasText: "25 ₽" }).waitFor();
    assert.equal(await regional.count(), 1);
    await setArea("Москва");
    await regional.filter({ hasText: "30 ₽" }).waitFor();
    assert.equal(await regional.count(), 1);
    await checkBookGaps(page);
  }
  if (fixture) {
    await page
      .getByRole("button", { name: "Спросить агента", exact: true })
      .first()
      .click();
    const dialog = page.locator("dialog[open]");
    await dialog.getByRole("button", { name: /Добавь банк Хлынов/ }).click();
    await dialog.getByText(/уже в реестре/).waitFor();
    assert.equal(await dialog.getByText("Подтвердить источник").count(), 0);
    await dialog
      .locator("input")
      .first()
      .fill("Добавь банк Тест https://example.org/new-bank");
    await dialog.getByRole("button", { name: "Спросить", exact: true }).click();
    await dialog.getByText("Подтвердить источник").waitFor();
    await dialog.getByText("Отменить").click();
    await page.keyboard.press("Escape");
    const state = await (await page.request.get(url + "/api/state")).json();
    assert.equal(Object.keys(state.banks).length, 20);
    assert.equal(state.review.total, 2);
    await page.locator('a[href="#history"]').click();
    await page
      .locator(".change")
      .filter({ hasText: "Резкое изменение" })
      .first()
      .click();
    await dialog.getByText(/Как меняется комиссия/).waitFor();
    await dialog.getByText("Как агент подтвердил условие").click();
    assert.match(await dialog.innerText(), /15.02.2026/);
    await page.keyboard.press("Escape");
    await page.locator('a[href="#review"]').click();
    const expert = page.locator(".expertQuestion");
    await expert.nth(1).waitFor();
    assert.match(await expert.nth(1).innerText(), /сноска/);
    await expert
      .nth(1)
      .getByRole("button", { name: "Проверить условие" })
      .click();
    await dialog.waitFor();
    assert.match(await dialog.innerText(), /5 %\*/);
    await page.keyboard.press("Escape");
    const form = expert.first().locator("form");
    const apply = form.getByRole("button", {
      name: "Применить выбранное условие",
    });
    await form.getByRole("radio", { name: /3 %/ }).check();
    assert.ok(await apply.isDisabled());
    await form
      .getByLabel("Основание решения")
      .fill("Версия для ИП сверена с документом банка");
    await page.screenshot({ path: ".local/reports/questions.png" });
    await apply.click();
    await page.getByText("Вопросы эксперту · 1", { exact: true }).waitFor();
    await page.reload();
    await page.getByText("Вопросы эксперту · 1", { exact: true }).waitFor();
    const verified = await (
      await page.request.get(url + "/api/tariffs")
    ).json();
    assert.equal(verified.find((x) => x.plan === "Спорный").amount, 3);
    await page
      .getByRole("button", { name: "Все предварительные строки" })
      .click();
    await page.locator(".reviewItem").first().waitFor();
  }
  if (live) {
    const reply = await page.request.post(url + "/api/ask", {
      headers: { "X-Tariff": "local" },
      data: { text: "Какие есть новости за сегодня?" },
    });
    assert.equal(reply.status(), 200);
    assert.ok((await reply.json()).text);
  }
  for (const section of [
    "history",
    "docs",
    "products",
    "savings",
    "news",
    "sources",
    "overview",
  ]) {
    await page.locator(`a[href="#${section}"]`).click();
    await page.waitForURL(url + "/#" + section);
    if (section === "docs" && fixture) {
      const container = page.locator(".supplements");
      await container.locator(":scope > summary").click();
      const article = container
        .locator(".bankReference")
        .filter({ hasText: "Комиссия за обслуживание" });
      await article.locator("summary").click();
      await article.getByText("Обновлено банком 16 января 2024").waitFor();
      await article.getByText(/^Текст получен .*МСК$/).waitFor();
      await article.getByText(/^Последняя попытка .*МСК$/).waitFor();
      await article.getByText("Показан сохранённый текст.").waitFor();
      await article
        .getByText("Сайт ограничил доступ", { exact: true })
        .waitFor();
      await container.locator(":scope > summary").click();

      const detailLoaded = page.waitForResponse((r) =>
        r.url().includes("/api/state?view=document&doc="),
      );
      await page.locator("main button.line").first().click();
      assert.equal((await detailLoaded).status(), 200);
      await page
        .locator("dialog[open]")
        .getByText(/SHA-256/)
        .waitFor();
      await page.keyboard.press("Escape");
      const archive = page
        .locator("main button.line")
        .filter({ hasText: "Учебные приложения к договору" });
      assert.match(await archive.innerText(), /прочитано 1 из 2/);
      await archive.click();
      const panel = page.locator("dialog[open] .archiveText");
      await panel.getByText(/Пропущено · DOC × 1/).waitFor();
      await panel
        .getByRole("button", { name: "Читать текст вложений" })
        .click();
      await panel.getByText("Найдено фрагментов · 15").waitFor();
      assert.equal(await panel.locator("details").count(), 12);
      await panel.getByText("Ещё фрагменты · 3").click();
      assert.equal(await panel.locator("details").count(), 15);
      await panel.getByRole("searchbox").fill("РАСЧЕТНЫЙ период номер 14");
      await panel
        .getByText("Найдено фрагментов · 1", { exact: true })
        .waitFor();
      await panel.locator("summary").click();
      assert.match(await panel.locator("pre").innerText(), /номер 14/);
      assert.equal(
        await page
          .locator("dialog[open]")
          .getByText("Сопоставление услуг")
          .count(),
        0,
      );
      await page.keyboard.press("Escape");
    }
    if (section === "products") await page.locator(".rawCatalog").waitFor();
    if (section === "savings") {
      const map = page.locator(".savTable");
      await map.waitFor();
      assert.ok((await map.locator("tbody td button").count()) >= 100);
      if (screenshots)
        await page.screenshot({ path: ".local/reports/savings.png" });
      await map.locator('button[aria-label^="ФОРА-БАНК · Депозит ·"]').click();
      const sourcePanel = page.locator(".savPanel");
      await sourcePanel.waitFor();
      const gap = await sourcePanel.innerText();
      assert.match(gap, /На странице нет читаемого текста/);
      assert.doesNotMatch(gap, /1 из 1 источников|Рассчитать условия/);
      assert.match(gap, /18 дек.*06:04 МСК/);
      assert.match(gap, /Последняя копия · 14 дек.*18:06 МСК/);
      const detail = sourcePanel.locator(".savDiagnostic");
      await detail.locator("summary").click();
      assert.match(
        await detail.innerText(),
        /На странице нет доступного текста/,
      );
      await page.keyboard.press("Escape");
      await sourcePanel.waitFor({ state: "hidden" });
      await page.getByRole("searchbox", { name: "Поиск банка" }).fill("альфа");
      await choose(page, "Продукт", "Депозит");
      assert.equal(await map.locator("tbody td button").count(), 1);
      await map.locator('button[aria-label^="Альфа-Банк · Депозит ·"]').click();
      await page
        .locator('.savPanel a[href="https://alfabank.ru/sme/deposits/"]')
        .waitFor();
      if (screenshots)
        await page.screenshot({ path: ".local/reports/savings-detail.png" });
      await page
        .getByRole("button", { name: "Открыть сценарий", exact: true })
        .click();
      await page.locator(".savPanel").waitFor({ state: "hidden" });
      await page.locator(".plResult").waitFor({ timeout: 20000 });
      assert.match(await page.locator(".plResult").innerText(), /из 1\b/);
      const tab = (name) =>
        page
          .locator(".plTabs")
          .getByRole("button", { name, exact: true })
          .click();
      const calculate = async () => {
        await page
          .getByRole("button", { name: "Сравнить условия", exact: true })
          .click();
        await page.locator(".plResult").waitFor({ timeout: 20000 });
      };
      const input = (label) => page.getByLabel(label, { exact: true });
      await tab("Накопительный счёт");
      await page.locator(".plResult").waitFor({ timeout: 20000 });
      await choose(page, "Портрет клиента", "ИП · 0–10 млн · 80%");
      assert.equal(await input("Сумма размещения").inputValue(), "242000");
      await input("Сумма размещения").fill("365000");
      await input("Начало периода").fill("2026-12-29");
      await input("Срок").fill("10");
      await input("Добавить свой расчёт").check();
      await input("Своя ставка годовых").fill("7,00");
      await calculate();
      const ownValue = async (label) =>
        (
          await page
            .locator(".plOwn .plStats > div")
            .filter({ has: page.getByText(label, { exact: true }) })
            .locator("strong")
            .innerText()
        ).replace(/\s+/g, "");
      assert.equal(await ownValue("Доход"), "700,00₽");
      if (fixture) console.log("RADAR_PROOF playwright savings 700,00");
      if (screenshots)
        await page.screenshot({ path: ".local/reports/savings-own.png" });
      for (const [name, key] of [
        ["Депозит", "deposit"],
        ["Овернайт", "overnight"],
        ["Налоговая копилка", "tax"],
      ]) {
        await tab(name);
        await page.locator(".plResult").waitFor({ timeout: 20000 });
        await input(key === "tax" ? "Начало периода" : "Дата размещения").fill(
          "2026-12-29",
        );
        if (key === "tax") {
          await input("Сумма операции 1").fill("2000000");
          await input("Срок").fill("33");
          await input("Добавить свой расчёт").check();
        }
        if (key === "deposit") await input("Срок").fill("7");
        if (fixture && key !== "tax") {
          await input("Сумма размещения").fill("365000");
          await input("Добавить свой расчёт").check();
          await input("Своя ставка годовых").fill("7");
        }
        await calculate();
        if (fixture || key === "tax") {
          const expected = {
            deposit: "490,00",
            overnight: "70,00",
            tax: "120000,00",
          }[key];
          const actual = await ownValue(key === "tax" ? "В резерв" : "Доход");
          assert.equal(actual, expected + "₽", key + " " + actual);
          if (fixture)
            console.log("RADAR_PROOF playwright " + key + " " + expected);
        }
        if (screenshots) {
          await page.evaluate(() => window.scrollTo(0, 0));
          await page.screenshot({ path: ".local/reports/" + key + ".png" });
        }
        const details = page.locator(".plDetail");
        if (await details.count()) {
          if (
            key === "overnight" &&
            (await details.locator(".plThesis").count()) &&
            (await details.locator(".plVariant").count())
          ) {
            assert.match(
              await details.locator(".plVariant").innerText(),
              /МСК/,
            );
          }
          for (const [section, control] of [
            ["Расчёт", ".plStatement"],
            ["История", ".plHistory"],
            ["Источники", ".plProof"],
          ]) {
            await details
              .getByRole("button", { name: section, exact: true })
              .click();
            await details.locator(control).first().waitFor();
            if (screenshots && control === ".plHistory" && key === "overnight")
              await details.screenshot({
                path: ".local/reports/overnight-history.png",
              });
          }
          assert.ok(
            (await details.locator('.plProof a[href^="https://"]').count()) > 0,
          );
        }
      }
    }
    if (section === "sources") await page.locator(".sourcesLayout").waitFor();
    if (section === "news" && fixture) {
      const article = page
        .locator(".newsPage .story")
        .filter({ hasText: "Изменения в тарифах" });
      await article.getByText("Почему в ленте").click();
      assert.match(await article.innerText(), /изменении условий для бизнеса/);
      assert.match(await article.innerText(), /15 декабря 2026/);
      assert.match(
        await article.locator("a").first().getAttribute("href"),
        /newsID=qa/,
      );
      for (const [filter, title, reason, date] of [
        [
          "Рынок и регулирование",
          "ЦБ изменил",
          "правил Банка России",
          "18 декабря 2026",
        ],
        ["Партнёрства", "соглашение", "сотрудничество", "17 декабря 2026"],
        [
          "Технологии и сервисы",
          "подбор ставки",
          "для розницы",
          "16 декабря 2026",
        ],
      ]) {
        await choose(page, "Тематика", filter);
        const only = page.locator(".newsPage .story");
        await only.filter({ hasText: title }).first().waitFor();
        assert.equal(await only.count(), 1);
        await only.getByText("Почему в ленте").click();
        if (filter === "Рынок и регулирование") {
          await only.getByText(/Обновлено в источнике/).click();
          const edit = await only.locator(".storyEdit").innerText();
          for (const text of [
            "ЦБ уточнит",
            "Сроки пока не объявлены",
            "Сроки опубликованы",
            "замечено правок · 1",
          ])
            assert.ok(edit.includes(text), text);
        }
        const body = await only.innerText();
        for (const field of [title, reason, date, "Тестовое СМИ"])
          assert.ok(body.includes(field), field);
      }
      await choose(page, "Тематика", "Сигналы рынка");
      await choose(page, "Направление новости", "Накопительные счета");
      const selectedStories = page.locator(".newsPage .story");
      await page.getByText("Найдено 1", { exact: true }).waitFor();
      assert.equal(await selectedStories.count(), 1);
      assert.match(await selectedStories.innerText(), /подбор ставки/);
      await choose(page, "Направление новости", "Все направления");
      await selectedStories.nth(1).waitFor();
      assert.ok((await selectedStories.count()) > 1);
      await page
        .locator(".newsFilters")
        .screenshot({ path: ".local/reports/watch-products.png" });
      await choose(page, "Тематика", "Вся лента");
      await selectedStories.nth(39).waitFor();
      const lead = page
        .locator(".marketBrief h3")
        .filter({ hasText: "по учебному пакету" });
      await lead.waitFor();
      assert.equal(
        await selectedStories.filter({ hasText: "по учебному пакету" }).count(),
        0,
      );
      await page
        .getByRole("button", { name: "Показать ещё", exact: true })
        .click();
      await selectedStories.nth(79).waitFor();
      await selectedStories.filter({ hasText: "по учебному пакету" }).waitFor();
      assert.ok(await lead.isVisible());
      await choose(page, "Тематика", "Вне темы");
      await page.getByText("Найдено 135", { exact: true }).waitFor();
      assert.equal(await selectedStories.count(), 40);
      await page
        .getByRole("button", { name: "Показать ещё", exact: true })
        .click();
      await selectedStories.nth(79).waitFor();
      const links = await selectedStories
        .locator("a")
        .evaluateAll((rows) => rows.map((x) => x.href));
      assert.equal(new Set(links).size, 80);
      await choose(page, "Направление новости", "Срочные депозиты");
      await selectedStories
        .filter({ hasText: "Архивное сообщение № 134" })
        .waitFor();
      assert.equal(await selectedStories.count(), 1);
      const search = page.getByRole("textbox", {
        name: "Поиск в архиве Market Watch",
      });
      await search.fill("Архивное сообщение № 125");
      await search.press("Enter");
      const summary = page.locator(".newsMatchSummary");
      await summary.getByText("Направление · 1", { exact: true }).waitFor();
      assert.equal(await selectedStories.count(), 0);
      await summary
        .getByRole("button", { name: "Показать все совпадения" })
        .click();
      await selectedStories
        .filter({ hasText: "Архивное сообщение № 125" })
        .waitFor();
      assert.equal(await search.inputValue(), "Архивное сообщение № 125");
      assert.equal(await selectedStories.count(), 1);
      await search.fill("  изменения в ТАРИФАХ ");
      await search.press("Enter");
      await article.getByText("Совпадение в заголовке").waitFor();
      await page
        .getByRole("button", { name: "Очистить поиск по архиву" })
        .click();
      await selectedStories.nth(39).waitFor();
      await page.evaluate(() => {
        location.hash = "news?story=QA-archive-125";
      });
      await page
        .getByText("Архивное сообщение № 125", { exact: true })
        .waitFor();
      await page
        .getByRole("button", { name: "Ко всей ленте Market Watch" })
        .click();
      await page.locator(".newsFilters").waitFor();
    }
    if (section === "sources" && fixture) {
      const rss = page.locator('[id="source-Тестовое СМИ"]');
      const caption = rss.locator(":scope > summary");
      assert.match(await caption.innerText(), /Новых · 0 · Исправлено · 1/);
      await caption.click();
      assert.match(
        await rss.locator(".rssWindow").innerText(),
        /Проверено записей · 3.*Исправлено · 1.*Без изменений · 2/,
      );
      await rss.getByRole("button", { name: /История проверок/ }).click();
      const windows = rss.locator(".sourceHistory .rssWindow");
      await windows.nth(1).waitFor();
      assert.doesNotMatch(
        await windows.first().innerText(),
        /Нет общих ссылок/,
      );
      assert.match(
        await windows.nth(1).innerText(),
        /Нет общих ссылок.*между проверками/,
      );
      await caption.click();
      const bank = page.locator("#source-sber");
      const head = bank.locator(":scope > summary");
      assert.match(await head.innerText(), /ошибок вне реестра 1/);
      if (!(await bank.evaluate((el) => el.open))) await head.click();
      await bank.getByText(/Все адреса реестра прочитаны/).waitFor();
      await bank
        .locator(".channelGrid")
        .getByText("Частично", { exact: true })
        .waitFor();
      await bank
        .getByRole("button", { name: "Дополнительные ссылки. Показать ошибки" })
        .click();
      const journal = bank.locator(".sourceAttempts");
      assert.equal(await journal.locator("article").count(), 1);
      assert.match(
        await journal.innerText(),
        /Вне реестра[\s\S]*expired.pdf[\s\S]*Прямой запрос · HTTP 404\. Браузер · Нет документа/,
      );
      const groups = bank.getByRole("group", { name: "Группа адресов" });
      await groups.getByRole("button", { name: "Реестр", exact: true }).click();
      assert.equal(await journal.locator("article").count(), 8);
      assert.doesNotMatch(await journal.innerText(), /expired.pdf/);
      await bank.getByRole("button", { name: /^Ещё \d+ из/ }).click();
      assert.ok((await journal.locator("article").count()) > 8);
      await groups
        .getByRole("button", { name: "Дополнительные ссылки", exact: true })
        .click();
      assert.equal(await journal.locator("article").count(), 1);
      await bank.getByRole("button", { name: "История проверок" }).click();
      await bank
        .locator(".sourceHistory")
        .getByText(/ошибок вне реестра 1/)
        .waitFor();
      for (const width of [1440, 390, 320]) {
        await page.setViewportSize({ width, height: 900 });
        const box = bank.locator(".sourceStatus");
        assert.ok(
          await box.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
          "Ширина журнала при " + width,
        );
        if (screenshots)
          await box.screenshot({
            path: ".local/reports/registry-" + width + ".png",
          });
      }
      await page.setViewportSize({ width: 1440, height: 920 });
      await head.click();
      const source = page.locator("#source-tbank");
      if (!(await source.evaluate((e) => e.open)))
        await source.locator(":scope > summary").click();
      await source.getByText("Адреса реестра", { exact: true }).waitFor();
      await source
        .getByRole("button", { name: /Нет записи о запросе ·/ })
        .click();
      assert.match(
        await source.locator(".sourceAttempts").innerText(),
        /Причина неизвестна/,
      );
      await source.locator(".pageVersions > summary").click();
      await source
        .getByRole("button", { name: "Условия для предпринимателя" })
        .click();
      const versions = page.locator("dialog[open]");
      await versions
        .locator(".currentText")
        .getByText("Срок акции в днях · 5")
        .waitFor();
      await versions
        .locator(".priorText")
        .getByText("Срок акции в днях · 4")
        .waitFor();
      await versions
        .getByRole("button", { name: /Предыдущая редакция/ })
        .click();
      await versions
        .locator(".currentText")
        .getByText("Срок акции в днях · 4")
        .waitFor();
      await versions.getByText("К новой редакции").click();
      await versions
        .locator(".currentText")
        .getByText("Срок акции в днях · 5")
        .waitFor();
      await page.keyboard.press("Escape");
      await source.locator(":scope > summary").click();
      const timeline = page.getByRole("region", { name: "План на сегодня" });
      await timeline.locator(".runSlot strong").nth(2).waitFor();
      assert.deepEqual(
        await timeline.locator(".runSlot strong").allTextContents(),
        ["06:00", "12:00", "18:00"],
      );
      await timeline.getByText("Настроить").click();
      const editor = page.locator("dialog[open]");
      await editor.getByText("Добавить запуск").click();
      await editor.locator(".runTimes input").nth(3).fill("12:00");
      await editor
        .getByRole("alert")
        .filter({ hasText: /разное время/ })
        .waitFor();
      await editor.locator(".runTimes input").nth(3).fill("22:00");
      await choose(page, "Интервал проверки лент", "Каждый час");
      await editor.getByText(/Проверка подождёт/i).waitFor();
      await editor.getByText("Сохранить").click();
      await timeline.getByText("22:00").waitFor();
      await timeline.getByText("Новостные ленты · каждый час").waitFor();
      const item = page.locator("#source-tochka");
      await item.locator(":scope > summary").click();
      await item
        .getByText(/Ограничение не говорит об отсутствии продукта/)
        .waitFor();
      await item.getByRole("button", { name: "Не загружено · 1" }).click();
      assert.match(
        await item.locator(".sourceAttempts").innerText(),
        /HTTP 403/,
      );
      await item.getByRole("button", { name: "Отложено · 1" }).click();
      assert.match(
        await item.locator(".sourceAttempts").innerText(),
        /next.pdf/,
      );
      await item.getByRole("button", { name: "История проверок" }).click();
      await item.locator(".sourceHistory article").nth(1).waitFor();
      assert.match(await item.locator(".channelGrid").innerText(), /14 дек/);
      assert.match(await item.locator(".channelGrid").innerText(), /18 дек/);
      assert.equal(await item.locator(".sourceHistory article").count(), 2);
      const priority = page.locator("#source-mkb");
      if (!(await priority.evaluate((e) => e.open)))
        await priority.locator(":scope > summary").click();
      await priority.getByText(/Вне очереди · 1/).waitFor();
      assert.match(
        await priority.locator(".channelGrid").innerText(),
        /На странице нет читаемого текста/,
      );
      await priority.getByRole("button", { name: "Не загружено · 1" }).click();
      assert.match(
        await priority.locator(".sourceAttempts").innerText(),
        /Истекло время ожидания страницы/,
      );
      const delayed = page.locator("#source-hlynov");
      if (!(await delayed.evaluate((e) => e.open)))
        await delayed.locator(":scope > summary").click();
      await delayed.getByText(/отложили дополнительные ссылки/).waitFor();
      await delayed
        .locator(".channelGrid")
        .getByText(/В PDF нет читаемого текста/)
        .waitFor();
      await delayed
        .getByRole("button", { name: "Дополнительные ссылки. Показать ошибки" })
        .click();
      const errors = delayed.locator(".sourceAttempts");
      assert.equal(await errors.locator("article").count(), 4);
      await delayed.getByRole("button", { name: "Не разобрано · 1" }).click();
      assert.equal(await errors.locator("article").count(), 1);
      assert.match(
        await errors.innerText(),
        /empty.pdf[\s\S]*проверьте другую публикацию/,
      );
      assert.doesNotMatch(
        await errors.innerText(),
        /ValueError|PdfTextMissing|delayed.pdf/,
      );
      await delayed.getByRole("button", { name: "Отложено · 1" }).click();
      const reason = await delayed.locator(".sourceAttempts").innerText();
      assert.match(reason, /delayed.pdf/);
      assert.match(reason, /трёх тайм-аутов/);
      assert.doesNotMatch(reason, /file-0.pdf/);
    }
  }
  await page.setViewportSize({ width: 390, height: 840 });
  if (fixture) {
    await page.locator(".monitor").waitFor();
    await page.screenshot({ path: ".local/reports/mobile-monitor.png" });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  }
  await page.getByRole("button", { name: "Разделы", exact: true }).click();
  await page.locator('a[href="#matrix"]').click();
  await page
    .locator('table.matrix[aria-busy="false"] tbody button')
    .first()
    .waitFor();
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  if (screenshots)
    await page.screenshot({ path: ".local/reports/mobile-matrix.png" });
  await page.getByRole("button", { name: "Разделы", exact: true }).click();
  await page.locator('a[href="#savings"]').click();
  await page.locator(".savTable").waitFor();
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  if (screenshots)
    await page.screenshot({ path: ".local/reports/mobile-savings.png" });
  await page
    .locator('.savTable button[aria-label^="Альфа-Банк · Овернайт ·"]')
    .click();
  await page.locator(".savPanel").waitFor();
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.keyboard.press("Escape");
  await page
    .locator(".plTabs")
    .getByRole("button", { name: "Налоговая копилка", exact: true })
    .click();
  await page.locator(".plResult").waitFor({ timeout: 20000 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "Ширина налоговой копилки",
  );
  if (screenshots)
    await page.screenshot({ path: ".local/reports/mobile-tax.png" });
  const logout = await page.request.post(url + "/api/logout", {
    headers: { "X-Tariff": "local" },
  });
  assert.equal(logout.status(), 200);
  assert.equal((await page.request.get(url + "/api/state")).status(), 401);
  assert.deepEqual(errors, []);
  console.log(
    "Playwright · вход, матрица, источник, разделы, мобильная навигация, выход",
    build.commit,
    "OK",
  );
} catch (error) {
  if (screenshots)
    await page.screenshot({
      path: ".local/reports/app-failed.png",
      mask: [page.locator("input")],
    });
  if (errors.length) console.error(errors);
  throw error;
} finally {
  await browser.close();
}
