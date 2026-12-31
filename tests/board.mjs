import assert from "node:assert/strict";
import { chromium } from "playwright";
import { readFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
// A clean CI checkout has no private monitoring reports. Render an isolated
// fixture in memory as well as checking the operator's unchanged dashboard.
const fixture = async (width, height, pending = false) => {
  const doc = await readFile("planning/index.html", "utf8");
  const marker =
    /<script id="snapshot" type="application\/json">([\s\S]*?)<\/script>/;
  const [, json] = doc.match(marker);
  const data = JSON.parse(json);
  const products = ["rko", "savings", "deposit", "overnight", "tax"];
  const metrics = [
    "numbers",
    "mapping",
    "extraction",
    "changes",
    "news_precision",
    "news_recall",
  ];
  const per = (keys, fn) => Object.fromEntries(keys.map((k) => [k, fn(k)]));
  const quality = {
    coverage: {
      state: "present",
      at: "2026-12-30T12:00:00+03:00",
      total: 125,
      selected: 34,
      explained: 31,
      rows: per(products, (k) => ({
        sourced: k === "rko" ? 20 : 6,
        comparable: k === "rko" ? 4 : 0,
        links: 71,
        read: 49,
        errors: 21,
        checks: 18,
        passed: 17,
        news: 7,
      })),
    },
    limits: per(metrics, (k) => ({
      threshold: k === "numbers" ? 99 : 90,
      minimum: k === "numbers" ? 299 : 29,
    })),
    independent:
      width === 320
        ? {
            state: "measured",
            rows: per(products, () =>
              per(metrics, (k) =>
                k === "numbers"
                  ? {
                      ratio: 0.99,
                      passed: false,
                      total: 100,
                      clusters: 1,
                      effective: 1,
                      deficit: 298,
                    }
                  : { ratio: null, passed: false },
              ),
            ),
          }
        : { state: "unsealed" },
  };
  data.github = {
    reviews: pending
      ? { forms: 1, cards: 1, byType: { bad: 1 } }
      : {
          forms: 6,
          cards: 42,
          byType: {
            first: 12,
            topics: 3,
            ubrr: 9,
            vtb: 7,
            rates: 1,
            terms: 10,
          },
        },
    technical: {
      revision: "a".repeat(40),
      at: "2026-12-30T11:00:00Z",
      statuses: { runtime_load: "fail" },
      quality,
      sweep: {
        read: 111,
        errors: 56,
        total: 167,
        seconds: 2821,
        idle: 9.2,
        active: 10.147,
        incidents: [
          { service: "collector", event: "oomKill", count: 4 },
          { service: "<unsafe>", event: "restarts", count: 2 },
        ],
      },
    },
    deployment: {
      version: "1.0.0-dev",
      commit: (pending ? "b" : "a").repeat(12),
      at: "2026-12-30T11:00:00Z",
    },
    monitoring: {
      day: "2026-12-30",
      at: "2026-12-30T09:30:00+03:00",
      changed: true,
      stats: {
        activeDocs: 348,
        onDate: 456,
        questions: 2,
        missingCitations: 3,
      },
      digest: {
        partial: true,
        clock: "09:00:24",
        outstanding: 0,
        needsCheck: 14,
      },
      runs: [
        {
          slot: "06:00",
          minutes: 43,
          seconds: 42,
          build: "a".repeat(12),
          status: "partial",
          errors: 56,
          collectorOom: 1,
          processorRestart: "06:42:39",
          attempted: 169,
          total: 170,
          read: 113,
          missing: 0,
          deferred: 1,
          tariffs: 14,
          news: 12,
          feeds: 3,
          avoided: 1743,
          load: { idle: 10.157, active: 12.105, matched: 5, total: 5 },
        },
        { slot: "12:00" },
      ],
    },
  };
  const technical = data.github.technical;
  technical.sweepProgress = {
    measuredAt: "2026-12-30T11:00:00Z",
    done: 11,
    total: 23,
    incidents: technical.sweep.incidents,
  };
  if (pending) technical.statuses.runtime_load = "missing";
  const names = [
    "runtime_load",
    "db_restore",
    "collector_rollback",
    "unit",
    "agent",
    "integration",
    "regression",
    "github_actions",
    "early_effect",
    "news_as_rate",
    "wrong_unit",
    "wrong_product",
    "wrong_region",
    "revoked_access",
    ...products.flatMap((p) =>
      ["calculations", "playwright", "browser_use"].map((t) => p + "." + t),
    ),
  ];
  const separate = pending && width === 320;
  const capacity = pending
    ? "short"
    : width === 320
      ? "mismatch"
      : width === 390
        ? "unsafe"
        : "equal";
  data.github.stageSpace = {
    commit:
      capacity === "mismatch" ? "c".repeat(12) : data.github.deployment.commit,
    at: "2024-03-03T04:12:00Z",
    availableMiB: capacity === "unsafe" ? "<unsafe>" : pending ? 8523 : 9216,
    requiredMiB: 9216,
  };
  if (!pending) {
    const hosted = width > 390;
    technical.browser = hosted
      ? { mode: "ci-browser", run: 978, job: 4005, attempt: 2 }
      : { mode: "browser" };
    for (const k of names)
      if (
        k.endsWith(".playwright") ||
        k.endsWith(".browser_use") ||
        k === "github_actions"
      )
        technical.statuses[k] = "pass";
    if (width === 320)
      technical.browser = {
        mode: "ci-browser",
        run: "1?bogus",
        job: 8,
        attempt: 3,
      };
  }
  technical.installed = {
    revision: (separate ? "b" : "a").repeat(40),
    sweep: {
      total: 183,
      read: 124,
      errors: 59,
      seconds: 3650,
      idle: 10.024,
      active: 9.461,
      incidents: [{ service: "db", event: "oomKill", count: 1 }],
    },
    statuses: {
      ...per(names, () => "pass"),
      runtime_load: "fail",
      "deposit.calculations": "missing",
      "tax.calculations": "missing",
      "overnight.calculations": "skip",
      "savings.calculations": "missing",
    },
  };
  const test = await browser.newPage({ viewport: { width, height } });
  test.setDefaultTimeout(3500);
  test.on("pageerror", (e) => errors.push(e.message));
  try {
    await test.setContent(
      doc.replace(marker, (tag) =>
        tag.replace(json, () =>
          JSON.stringify(data).replaceAll("<", "\\u003c"),
        ),
      ),
    );
    async function verifySummary() {
      await test.locator("nav [data-view=releases]").click();
      const release = test.locator(".releaseSummary");
      await release.waitFor();
      const revisions = release.locator(".releaseRow");
      assert.equal(await revisions.count(), 2);
      assert.match(await revisions.nth(0).innerText(), /aaaaaaaaaaaa/);
      assert.match(
        await revisions.nth(1).innerText(),
        pending ? /bbbbbbbbbbbb/ : /aaaaaaaaaaaa/,
      );
      const reports = release.locator(".releaseRow strong");
      const capacityNote = release.locator(".stageSpace");
      if (["mismatch", "unsafe"].includes(capacity)) {
        assert.equal(await capacityNote.count(), 0);
      } else {
        assert.match(
          (await capacityNote.innerText()).replace(/\s/g, " "),
          pending ? /не хватает 693 МиБ/ : /места достаточно/,
        );
      }
      if (separate) {
        assert.match(await release.innerText(), /124 из 183/);
        assert.deepEqual(await reports.allInnerTexts(), ["0 / 29", "24 / 29"]);
        assert.equal(
          await release
            .getByText("Сравнить код", { exact: false })
            .getAttribute("href"),
          "https://github.com/" +
            data.repo +
            "/compare/" +
            "b".repeat(40) +
            "..." +
            "a".repeat(40),
        );
        await release.locator("summary").click();
        assert.equal(await release.locator("li:visible").count(), 5);
        assert.match(await release.innerText(), /Копилки · Расчёт/);
      } else if (pending) {
        assert.equal(await reports.nth(1).innerText(), "Нет отчёта");
        assert.equal(await release.locator("summary").count(), 0);
        assert.equal(await release.locator("a[href*='/compare/']").count(), 0);
      } else {
        assert.equal(
          await reports.nth(0).innerText(),
          await reports.nth(1).innerText(),
        );
        assert.match(await release.innerText(), /Версии кода совпадают/);
      }
      assert.match(
        await release.locator(".branchFacts").innerText(),
        width === 320 ? /измерений · 5 из 30/ : /измерений · 0 из 30/,
      );
      assert.ok(
        await release.evaluate(
          (el) =>
            el.scrollWidth <= el.clientWidth + 1 &&
            document.documentElement.scrollWidth <= innerWidth + 1,
        ),
        "release width " + width,
      );
      if (process.env.PREVIEW)
        await release.screenshot({
          path:
            ".local/reports/release-" +
            width +
            (pending ? "-pending" : "") +
            ".png",
        });
      await release
        .getByRole("button", { name: "К результатам приёмки" })
        .click();
    }
    const proof = test.locator(".technical .browserOrigin");
    if (pending || width === 320) assert.equal(await proof.count(), 0);
    else if (width > 390) {
      assert.equal(
        await proof.locator("a").getAttribute("href"),
        "https://github.com/" + data.repo + "/actions/runs/978/job/4005",
      );
      assert.match(await proof.innerText(), /попытка 2/);
    } else assert.match(await proof.innerText(), /локальная проверка/);
    const installed = test.locator(".technical .stageBuild");
    assert.match(await installed.innerText(), /На тесте 1\.0\.0-dev/);
    assert.equal(
      await installed.locator(":scope > .runError").count(),
      pending && !separate ? 1 : 0,
    );
    const space = installed.locator(".stageSpace");
    if (["mismatch", "unsafe"].includes(capacity))
      assert.equal(await space.count(), 0);
    else {
      const message = (await space.innerText()).replace(/\s/g, " ");
      assert.match(message, /обновите замер/);
      assert.match(message, /требуется 9 216 МиБ/);
      assert.match(
        message,
        pending ? /не хватает 693 МиБ/ : /места достаточно/,
      );
      assert.equal(
        await installed.locator(".shortfall").count(),
        pending ? 1 : 0,
      );
    }
    const second = installed.locator(".installedChecks");
    assert.equal(await second.count(), separate ? 1 : 0);
    if (separate) {
      assert.equal(await second.locator("summary b").innerText(), "24 / 29");
      assert.equal(
        await test.locator(".technical .score").innerText(),
        "0 / 29",
      );
      await second.locator("summary").click();
      assert.equal(await second.locator(".manualSweep .runError").count(), 2);
      assert.match(await second.innerText(), /База.+нехватки памяти · 1/);
      assert.match(await second.innerText(), /Прочитано 124 из 183/);
      assert.equal(await second.locator("li:visible").count(), 5);
      assert.match(await second.innerText(), /Ошибка.+1/);
      assert.match(await second.innerText(), /Нет отчёта · 3/);
      assert.match(await second.innerText(), /Пропущено · 1/);
      assert.match(await second.innerText(), /Копилки · Расчёт/);
      assert.ok(
        await installed.evaluate((n) => n.scrollWidth <= n.clientWidth + 1),
      );
      await second.locator("summary").click();
    }
    assert.equal(
      await installed.locator("a").innerText(),
      data.github.deployment.commit + " ↗",
    );
    const loads = test.locator(".technical > .manualSweep");
    const details = await loads.innerText();
    if (pending) {
      assert.match(details, /Обработано источников · 11 из 23/);
      assert.match(details, /Снимок на .+14:00 МСК/);
      assert.match(details, /Итогового отчёта пока нет/);
      assert.match(details, /Сборщик.+нехватки памяти · 4/);
      assert(
        !/unsafe|Проверка пройдена|Проверка не пройдена|111 из/.test(details),
      );
      assert(
        await loads.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      );
      await verifySummary();
      return;
    }
    assert(!details.includes("11 из 23"));
    assert.match(details, /Прочитано 111 из 167.+Ошибок 56/);
    assert.match(details, /Сборщик.+нехватки памяти · 4/);
    assert.match(details, /Проверка не пройдена/);
    assert(!details.includes("unsafe"));
    assert(await loads.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
    const trial = test.locator(".monitoring");
    assert.equal(await trial.locator(".stageRun").count(), 2);
    assert.equal(await trial.locator(".unseen").innerText(), "Пока нет отчёта");
    assert.match(await trial.innerText(), /Ошибок · 56/);
    assert.match(
      await trial.locator(".processorIncident").innerText(),
      /06:42:39.+перезапустился.+06:00/,
    );
    assert.match(await trial.innerText(), /Без попытки · 1/);
    assert.match(
      await trial.locator(".memoryIncident").innerText(),
      /06:00.+памяти.+не пройдена/,
    );
    assert.equal(await trial.locator(".loadResult:visible").count(), 0);
    await trial.locator("summary").click();
    assert.match(await trial.locator(".loadResult").innerText(), /5 из 5/);
    assert.match(
      await trial.locator(".digestResult").innerText(),
      /в работе · 0.+повторной проверки · 14/,
    );
    assert.ok(await trial.evaluate((el) => el.scrollWidth <= el.clientWidth));
    await test.locator(".technical [data-view=quality]").click();
    assert.equal(await test.locator("#q:visible,#filters select").count(), 0);
    assert.equal(await test.locator(".reach tbody tr").count(), 5);
    assert.match(
      await test.locator(".reach tbody tr").first().innerText(),
      /49\s*\/ 71/,
    );
    assert.match(
      await test.locator(".pressSummary").innerText(),
      /34 сигналов из 125/,
    );
    const reviews = test.locator(".reviewsPanel");
    if (pending) assert.equal(await reviews.count(), 0);
    else {
      assert.equal(await reviews.locator("dt").count(), 6);
      assert.match(await reviews.innerText(), /Карточек · 42/);
      assert.match(await reviews.innerText(), /qa-reviews\.html/);
      assert.equal(await reviews.locator("a").count(), 0);
      assert.ok(
        await reviews.evaluate((el) => el.scrollWidth <= el.clientWidth),
      );
    }
    assert.equal(await test.locator(".thresholds details").count(), 6);
    assert.match(
      await test.locator(".thresholds .context").first().innerText(),
      width === 320 ? /Измерено 5 из 30/ : /Измерено 0 из 30/,
    );
    await test.locator(".thresholds summary").first().click();
    const first = test.locator("[data-rel=qa-numbers]");
    assert.equal(await first.locator(".measure:visible").count(), 5);
    assert.match(await first.innerText(), /от 99 %/);
    assert.match(
      await first.innerText(),
      width === 320 ? /Не хватает 298/ : /Не измерено/,
    );
    assert.equal(await test.locator(".measure .pass").count(), 0);
    if (process.env.PREVIEW)
      await test.screenshot({
        path: ".local/reports/qa-" + width + ".png",
        fullPage: true,
      });
    assert.ok(
      await test.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Acceptance " + width,
    );
    await verifySummary();
    await test.locator(".decision button").click();
    await test.locator("#detail[open]").waitFor();
  } finally {
    await test.close();
  }
};
const reconnect = async () => {
  const tab = await browser.newPage();
  try {
    const source = await readFile("planning/index.html", "utf8");
    let retries = 0;
    await tab.clock.install();
    await tab.route("http://localhost:8740/**", (route) => {
      if (route.request().url().endsWith("/board.json")) {
        retries++;
        return retries === 1
          ? route.fulfill({ status: 503 })
          : route.fulfill({ json: model });
      }
      return route.fulfill({ contentType: "text/html", body: source });
    });
    const model = JSON.parse(
      source.match(
        /<script id="snapshot" type="application\/json">([\s\S]*?)<\/script>/,
      )[1],
    );
    await tab.goto("http://localhost:8740/");
    const wait = async (fragment) => {
      await tab.clock.fastForward(5100);
      await tab
        .locator("#stamp")
        .filter({ hasText: fragment })
        .waitFor({ state: "attached", timeout: 2500 });
    };
    await wait("прервана");
    await tab.locator('[data-view="releases"]').first().click();
    assert.match(await tab.locator("#stamp").innerText(), /прервана/);
    await wait("автообновление");
    assert.equal(retries, 2);
  } finally {
    await tab.close();
  }
};
const page = await browser.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.setDefaultTimeout(3500);
try {
  await reconnect();
  await fixture(320, 740);
  await fixture(320, 740, true);
  await fixture(1400, 920, true);
  for (const [width, height] of [
    [1400, 920],
    [390, 840],
  ]) {
    await fixture(width, height);
    await page.setViewportSize({ width, height });
    await page.goto(
      process.env.BOARD_URL || pathToFileURL("planning/index.html").href,
    );
    await page.locator(".focus").waitFor();
    const history = page.locator('details[data-rel="past-checks"]');
    if (await history.count()) {
      assert.equal(await page.locator(".row.check:visible").count(), 5);
      const toggle = history.locator("summary");
      await toggle.click();
      assert.ok((await history.locator(".row.check:visible").count()) > 0);
      await toggle.click();
    }
    const tech = page.locator(".technical");
    if (await tech.count()) {
      assert.equal(await tech.locator(".grade").count(), 29);
      assert.equal(
        await tech.locator(".score").innerText(),
        (await tech.locator(".grade.ok").count()) + " / 29",
      );
      assert.equal(await tech.locator("tbody tr").count(), 5);
      await tech.locator('[data-rel="technical-0"] summary').click();
      assert.equal(
        await tech.locator("details[open] .line:visible").count(),
        5,
      );
      await tech.locator('[data-rel="technical-0"] summary').click();
    }
    const trial = page.locator(".monitoring");
    if (await trial.count()) {
      assert.ok(await trial.locator(".stageRun").count());
      assert.equal(await trial.locator(".runMeta:visible").count(), 0);
      const toggle = trial.locator("summary");
      await toggle.click();
      assert.equal(
        await trial.locator(".runMeta:visible").count(),
        await trial.locator(".runScale").count(),
      );
      assert.equal(
        await trial.evaluate((el) => el.scrollWidth <= el.clientWidth),
        true,
      );
      if (process.env.PREVIEW)
        await trial.screenshot({
          path: ".local/reports/trial-" + width + ".png",
        });
      await toggle.click();
    }
    if (process.env.PREVIEW) {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: ".local/reports/board-" + width + ".png" });
    }
    for (const view of ["map", "board", "releases", "quality", "overview"]) {
      await page.locator("nav [data-view=" + view + "]").click();
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        view + " " + width,
      );
      if (view === "map") {
        assert.equal(await page.locator(".road details").count(), 7);
        await page.locator("#version").selectOption("0.6.0");
        await page.locator("#epic").selectOption("MON");
        await page.locator('button.row[data-id="MON-014"]').click();
        await page.locator('dialog[open] button[data-id="MON-007"]').click();
        await page
          .getByRole("dialog")
          .getByText(/MON-007 ·/)
          .waitFor();
        await page.keyboard.press("Escape");
      }
      if (view === "board") {
        assert.equal(await page.locator(".card").count(), 49);
        const history = page.locator('details[data-rel="past-checks"]');
        if (await history.count()) {
          assert.equal(await page.locator(".row.check:visible").count(), 5);
          const toggle = history.locator("summary");
          await toggle.click();
          assert.ok((await history.locator(".row.check:visible").count()) > 0);
          await toggle.click();
        }
        const tech = page.locator(".technical");
        if (await tech.count()) {
          assert.equal(await tech.locator(".grade").count(), 29);
          assert.equal(
            await tech.locator(".score").innerText(),
            (await tech.locator(".grade.ok").count()) + " / 29",
          );
          assert.equal(await tech.locator("tbody tr").count(), 5);
          await tech.locator('[data-rel="technical-0"] summary').click();
          assert.equal(
            await tech.locator("details[open] .line:visible").count(),
            5,
          );
          await tech.locator('[data-rel="technical-0"] summary').click();
        }
        if (process.env.PREVIEW)
          await page.screenshot({
            path: ".local/reports/kanban-" + width + ".png",
          });
        await page.locator("#q").fill("SAV-005");
        await page.locator(".card").click();
        await page
          .locator("dialog h2")
          .filter({ hasText: "налоговую копилку" })
          .waitFor();
        await page.getByRole("button", { name: "Закрыть" }).click();
        await page.locator("[data-clear]").click();
      }
      if (view === "releases") {
        assert.equal(await page.locator("section.panel").count(), 7);
        await page
          .locator(".subhead .pill")
          .first()
          .evaluate((el) => el.append(" · " + "f".repeat(80)));
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "Длинная версия " + width,
        );
      }
    }
    console.log(width, "OK");
  }
  assert.deepEqual(errors, []);
} finally {
  if (errors.length) console.log(errors);
  await browser.close();
}
