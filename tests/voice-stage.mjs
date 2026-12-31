// Only the isolated test deployment. No real microphone, task submissions or read receipts.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { chromium } from "playwright";

const stage = "https://radar-test.aimolniya.ru";
const revision = process.env.TEST_BUILD?.slice(0, 12);
assert.match(revision || "", /^[0-9a-f]{12}$/);
const outage = process.argv.includes("--speech-off");
const example = process.argv.includes("--fee-low")
  ? "low"
  : process.argv.includes("--fee-high")
    ? "high"
    : "exact";
const charge = example !== "exact";
const file = resolve(".local/asr-qa/" + example + ".wav");
assert.equal(readFileSync(file).subarray(0, 4).toString(), "RIFF");
const browser = await chromium.launch({
  args: [
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
    "--use-file-for-fake-audio-capture=" + file + "%noloop",
  ],
  executablePath: process.env.CHROMIUM || undefined,
});
const page = await browser.newPage({
  viewport: { width: 1340, height: 885 },
  locale: "ru-RU",
});
page.setDefaultTimeout(35000);
const errors = [];
let audio = 0,
  changes = 0;
page.on("pageerror", () => errors.push("page"));
page.on("request", (req) => {
  const path = new URL(req.url()).pathname;
  if (path === "/api/audio/transcriptions") audio++;
  if (req.method() === "POST" && path === "/api/tasks") changes++;
});
page.on("response", (res) => {
  const path = new URL(res.url()).pathname;
  if (
    res.status() >= 500 &&
    !(outage && res.status() === 503 && path === "/api/audio/transcriptions")
  )
    errors.push([path, res.status()]);
});
const click = async (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
try {
  const build = await (
    await page.request.get(stage + "/api/build", { maxRedirects: 0 })
  ).json();
  assert.equal(build.test, true);
  assert.equal(build.commit, revision);
  const [username, password] = readFileSync(
    ".local/test-stage/access.txt",
    "utf8",
  ).split("\n");
  const login = await page.request.post(stage + "/api/login", {
    headers: { "x-tariff": "local" },
    data: { username, password },
    maxRedirects: 0,
  });
  assert.equal(login.status(), 200);
  await page.goto(stage + "/#tasks");
  const field = page.locator("#taskPrompt");
  const typed = "Проверь условия ВТБ";
  if (outage) await field.fill(typed);
  await click("Диктовать");
  await page
    .locator(".voiceStop span")
    .filter({ hasText: outage ? /0:0[1-9]/ : /0:1\d/ })
    .waitFor();
  const started = Date.now();
  const wait = page.waitForResponse(
    (r) => r.url() === stage + "/api/audio/transcriptions",
  );
  await page.locator(".voiceStop").click();
  const response = await wait;
  assert.equal(response.status(), outage ? 503 : 200);
  if (outage) {
    await page.locator(".voiceControl [role=alert]").waitFor();
    assert.equal(await field.inputValue(), typed);
    await click("Спросить агента");
    const dialog = page.locator("dialog[open]");
    const question = "Какие тарифы изменились?";
    await dialog.locator("input").first().fill(question);
    const answer = page.waitForResponse((r) => r.url() === stage + "/api/ask");
    await dialog.getByRole("button", { name: "Спросить", exact: true }).click();
    assert.equal((await answer).status(), 200);
    await dialog.locator(".answer").waitFor();
    assert.ok((await dialog.locator(".answer").innerText()).length > 3);
    await page.keyboard.press("Escape");
    assert.equal(
      (await page.request.get(stage + "/api/state?view=desk")).status(),
      200,
    );
    console.log(
      "Text retained, typed chat and monitoring available during speech outage",
    );
  } else {
    await page.getByRole("button", { name: "Отменить вставку" }).waitFor();
    const firstAndFinal = Date.now() - started;
    const raw = await field.inputValue();
    let suggested = 0;
    const offers = page
      .locator(".voiceControl button")
      .filter({ hasText: /Заменить «/ });
    while ((await offers.count()) && suggested < 4) {
      await offers.first().click();
      suggested++;
    }
    const output = await field.inputValue();
    // Select only suggestions actually offered to the user. Replacing
    // the transcript with the expected text would mask a speech failure.
    assert.deepEqual(
      output.match(/\d+(?:[.,]\d+)?/g),
      raw.match(/\d+(?:[.,]\d+)?/g),
    );
    if (charge) {
      assert.match(output, /по РКО у/i);
      assert.match(output, /физическому лицу/i);
      await click("Заполнить из текста");
      assert.equal(
        await page.getByLabel("Условие", { exact: true }).inputValue(),
        "fee_above",
      );
      assert.equal(
        await page.getByLabel("Услуга РКО", { exact: true }).inputValue(),
        "person",
      );
      // The numeric editor can retain a decimal scale (2 and 2.0).
      // Match the entire value without rounding, coercion or parseFloat.
      assert.match(
        await page.getByLabel("Порог комиссии, %").inputValue(),
        example === "low" ? /^0\.20*$/ : /^2(?:\.0+)?$/,
      );
      const chosen = page.locator(".taskBankList summary");
      assert.match(await chosen.innerText(), /Альфа/);
      assert.match(await chosen.innerText(), /Сбер/);
      assert.equal(
        await page.locator(".taskBankList input:checked").count(),
        2,
      );
    } else {
      assert.match(output, /50\s+(млн|миллион)/i);
      assert.match(output, /овернайт/i);
      assert.match(output, /из тройки/i);
      assert.match(output, /основных конкурентов/i);
      await click("Заполнить из текста");
      assert.equal(
        await page.getByLabel("Группа сравнения", { exact: true }).inputValue(),
        "key",
      );
      assert.equal(
        await page.getByLabel("Условие", { exact: true }).inputValue(),
        "rank",
      );
      const clock = page.getByLabel("Время запуска");
      assert.equal(await clock.inputValue(), "09:30");
      await clock.fill("10:00");
      assert.equal(
        Number(await page.getByLabel("Сумма размещения").inputValue()),
        50000000,
      );
      assert.equal(await clock.inputValue(), "10:00");
      assert.equal(
        await page.getByLabel("Наблюдаемый банк", { exact: true }).inputValue(),
        "alfa",
      );
      assert.equal(await page.getByLabel("Граница топа").inputValue(), "3");
      assert.equal(
        await page.locator(".taskBankList input:checked").count(),
        6,
      );
    }
    await page
      .locator(".taskEditor")
      .getByRole("button", { name: "Отменить", exact: true })
      .click();
    await field.fill(typed);
    await click("Диктовать");
    await page.locator(".voiceStop").waitFor();
    await click("Отменить диктовку");
    assert.equal(await field.inputValue(), typed);
    console.log(
      JSON.stringify({
        firstAndFinal,
        suggested,
        example,
        transcript: suggested ? "accepted-hints" : "direct",
      }),
    );
  }
  await page.goto(stage + "/#inbox");
  await page.getByLabel("Поиск по уведомлениям").waitFor();
  await page.locator(".inboxItem").first().waitFor();
  assert.equal(audio, 1);
  assert.equal(changes, 0);
  assert.deepEqual(errors, []);
  console.log("Voice acceptance", revision, "OK");
} finally {
  await page.request
    .post(stage + "/api/logout", { headers: { "x-tariff": "local" } })
    .catch(() => {});
  await browser.close();
}
