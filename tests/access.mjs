import { chromium } from "playwright";
import { speechHints } from "../src/speechHints.js";
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
const url = process.env.RADAR_QA_URL;
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(url))
  throw Error("Только одноразовый локальный стенд");
const password = process.env.RADAR_QA_PASSWORD;
const browser = await chromium.launch({
  args: [
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
  ],
  executablePath: process.env.CHROMIUM || undefined,
});
const errors = [];
async function tab(width) {
  const page = await browser.newPage({
    viewport: { width, height: width < 700 ? 844 : 920 },
  });
  page.setDefaultTimeout(5000);
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 500)
      errors.push(new URL(r.url()).pathname + " " + r.status());
  });
  page.on("request", (req) => {
    if (req.url().includes("join=")) errors.push("Токен в запросе");
  });
  return page;
}
const admin = await tab(1360);
const guest = await tab(390);
const replay = await tab(680);
mkdirSync(".local/reports", { recursive: true });
async function capture(page, name) {
  await page.screenshot({
    path: ".local/reports/access-" + name + ".png",
    animations: "disabled",
    maskColor: "#c7ccd3",
    mask: [
      page.locator('input[readonly]:visible,input[type="password"]:visible'),
    ],
  });
}
async function openProfile(page) {
  await page.locator("#content").waitFor();
  if (await page.locator(".navTrigger").isVisible())
    await page.locator(".navTrigger").click();
  await page.locator(".accountNav").click();
  await page.getByLabel("Рабочее пространство", { exact: true }).waitFor();
}
async function signup(page, link, name) {
  await page.goto(link);
  await page.locator("[name=name]").waitFor();
  assert.equal(new URL(page.url()).hash, "");
  await page.locator("[name=name]").fill("Участник команды");
  await page.locator("[name=username]").fill(name);
  await page.locator("[name=password]").fill(password);
  await page.locator("form button[type=submit]").click();
}
try {
  const info = await (
    await admin.request.get(url + "/api/build", { maxRedirects: 0 })
  ).json();
  assert.equal(info.commit, "personal-ci");
  await admin.goto(url);
  await admin.locator("[name=username]").fill("owner");
  await admin.locator("[name=password]").fill(password);
  await admin.locator("form button[type=submit]").click();
  await admin.locator("#content").waitFor();
  await admin.getByRole("link", { name: "Исследования", exact: true }).click();
  await admin.getByLabel("Новое исследование").fill("Какие источники у Сбера?");
  await admin.getByRole("button", { name: "Запустить в фоне" }).click();
  await admin.locator(".rsFocus").waitFor();
  await admin.reload();
  await admin.locator(".rsFocus .rsState.done").waitFor({ timeout: 18000 });
  assert.equal(await admin.locator(".rsStep").count(), 3);
  await admin.locator(".rsStep").first().locator("summary").click();
  await admin.locator(".rsStep .rsSource").first().waitFor();
  await capture(admin, "research");
  const sharing = admin.locator(".spaceSharing");
  await sharing.locator("summary").click();
  await sharing.locator("select").selectOption("savings");
  await sharing.locator("[name=title]").fill("Источники для планёрки");
  await sharing.getByRole("button", { name: "Передать команде" }).click();
  const sharedLink = await sharing.locator("a").getAttribute("href");
  assert(sharedLink.includes("team=savings&share="));
  const sharedId = sharedLink.split("share=")[1];
  await sharing.locator("summary").click();
  const skills = admin.locator(".bkBox");
  await skills.locator("summary").click();
  await skills.getByText("Создать навык").click();
  await skills.locator("[name=bank]").selectOption("alfa");
  await skills.locator("[name=name]").fill("Переводы сверх лимита");
  await skills.locator("[name=phrases]").fill("Переводы физическим лицам");
  await skills.locator("[name=expected]").fill("сверх лимита");
  await skills.getByText("Проверить версию").click();
  await skills.getByRole("button", { name: "Принять версию 1" }).waitFor();
  await capture(admin, "skill");
  await skills.getByRole("button", { name: "Принять версию 1" }).click();
  await skills.getByText("Действует версия 1.").waitFor();
  await skills.getByRole("button", { name: "Изменить правило" }).click();
  await skills.locator("[name=phrases]").fill("физическим лицам сверх лимита");
  await skills.getByText("Проверить версию").click();
  await skills.getByRole("button", { name: "Принять версию 2" }).click();
  await skills.getByText("Действует версия 2.").waitFor();
  await skills.locator(".bkExpand").filter({ hasText: "v1" }).click();
  await skills
    .getByRole("button", { name: "Сравнить с v2 на текущих документах" })
    .click();
  await skills
    .getByText("Сравнение на текущих документах", { exact: true })
    .waitFor();
  await skills.getByRole("button", { name: "Вернуть версию 1" }).click();
  await skills.getByText("Действует версия 1.").waitFor();
  await skills.locator("summary").click();
  await admin.locator(".rsSettings summary").click();
  await admin
    .getByLabel("Навык чтения", { exact: true })
    .selectOption({ index: 1 });
  await admin.getByLabel("Лимит шагов", { exact: true }).selectOption("1");
  await admin
    .getByLabel("Новое исследование")
    .fill("Проверь переводы по правилу команды");
  await admin.getByRole("button", { name: "Запустить в фоне" }).click();
  await admin
    .locator(".rsResults")
    .getByText("Переводы физическим лицам сверх лимита по пакету Контроль")
    .waitFor({ timeout: 12000 });
  await openProfile(admin);
  const keys = admin.locator(".acKeys");
  await keys.locator("summary").click();
  await keys.getByLabel("Название интеграции").fill("Проверка отчёта");
  await keys.getByLabel("Срок действия").selectOption("1");
  await keys.getByText("Создать ключ").click();
  const secret = await keys.getByLabel("Новый ключ интеграции").inputValue();
  assert.ok(secret.startsWith("tr1_"));
  const auth = { Authorization: "Bearer " + secret };
  assert.equal(
    (
      await admin.request.get(url + "/v1/directory", { headers: auth })
    ).status(),
    200,
  );
  await keys.getByText("Скрыть ключ").click();
  assert.ok(!(await admin.content()).includes(secret));
  await keys.getByText("Проверка отчёта", { exact: true }).waitFor();
  await capture(admin, "keys");
  const docsPromise = admin.waitForEvent("popup");
  await keys.getByText("Схема API в Swagger").click();
  const swagger = await docsPromise;
  const ext = [];
  swagger.on("request", (req) => {
    if (new URL(req.url()).origin !== url && req.url().startsWith("http"))
      ext.push(new URL(req.url()).origin);
  });
  swagger.on("pageerror", (e) => errors.push(e.name));
  await swagger
    .locator("#operations-Условия_и_события-tariffs, .opblock")
    .first()
    .waitFor({ timeout: 12000 });
  assert.equal(await swagger.locator(".opblock").count(), 8);
  await swagger.locator("button.authorize").first().click();
  await swagger.locator(".auth-container input").fill(secret);
  await swagger.locator(".auth-btn-wrapper button.authorize").click();
  await swagger.locator(".auth-btn-wrapper .btn-done").click();
  const directory = swagger
    .locator(".opblock")
    .filter({ has: swagger.locator('[data-path="/directory"]') });
  await directory.locator(".opblock-summary-control").click();
  await directory.locator(".try-out__btn").click();
  const replied = swagger.waitForResponse(url + "/v1/directory");
  await directory.locator(".execute").click();
  assert.equal((await replied).status(), 200);
  assert.deepEqual(ext, []);
  assert.ok(
    !(
      await swagger.evaluate(() =>
        JSON.stringify([localStorage, sessionStorage]),
      )
    ).includes(secret),
  );
  await swagger.close();
  admin.once("dialog", (d) => d.accept());
  await keys.getByText("Отозвать ключ").click();
  await keys.getByText("Доступ по ключу закрыт.").waitFor();
  assert.equal(
    (
      await admin.request.get(url + "/v1/directory", { headers: auth })
    ).status(),
    401,
  );
  await keys.locator("summary").click();
  const connector = admin.locator(".acConnector");
  await connector.locator("summary").click();
  await connector.locator("input[name=name]").fill("Сводка отдела");
  await connector.locator("select[name=team]").selectOption("savings");
  await connector
    .locator("input[name=endpoint]")
    .fill("https://mock.example.org/mcp");
  await connector.locator("input[name=key]").fill("fixture-mcp-only");
  await connector.locator("input[name=target]").fill("radar://test/forecast");
  await connector.getByText("Дать доступ команде").click();
  await connector.locator(".acRow").waitFor();
  assert.ok(!(await admin.content()).includes("fixture-mcp-only"));
  await connector.locator("summary").click();
  const model = admin.locator(".acModel");
  await model.locator("summary").click();
  await model.locator("[name=endpoint]").fill("https://mock.example.org/v1");
  await model.locator("[name=model]").fill("test-model");
  await model.locator("[name=key]").fill("fixture-model-key");
  await model.locator("[name=daily]").fill("5000");
  await model.getByText("Сохранить", { exact: true }).click();
  await model.getByText("Проверить подключение", { exact: true }).click();
  await model.getByText("Инструмент вызван.", { exact: false }).waitFor();
  await model.getByText("Включить модель", { exact: true }).click();
  await model.getByText("Выключить модель", { exact: true }).waitFor();
  assert.equal(await model.locator("[name=key]").inputValue(), "");
  assert.ok(!(await admin.content()).includes("fixture-model-key"));
  await capture(admin, "model");
  admin.once("dialog", (dialog) => dialog.accept());
  await model.getByText("Удалить ключ", { exact: true }).click();
  await model.getByText("Ключ и настройки удалены.", { exact: true }).waitFor();
  await model.locator("summary").click();
  await admin
    .getByLabel("Рабочее пространство", { exact: true })
    .selectOption("savings");
  await admin.getByLabel("Роль сотрудника").selectOption("editor");
  await admin.getByText("Создать ссылку", { exact: true }).click();
  const link = await admin.getByLabel("Одноразовая ссылка").inputValue();
  assert.equal(new URL(link).origin, url);
  await capture(admin, "team");
  await signup(guest, link, "colleague");
  await openProfile(guest);
  await guest
    .getByText("Можно управлять заданиями команды", { exact: false })
    .waitFor();
  assert.equal(
    await guest
      .getByLabel("Рабочее пространство", { exact: true })
      .locator("option")
      .count(),
    1,
  );
  assert.equal(
    await guest.getByText("Создать ссылку", { exact: true }).count(),
    0,
  );
  assert.equal(await guest.locator(".acModel").count(), 0);
  await capture(guest, "mobile");
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  assert.equal(
    (
      await guest.request.post(url + "/api/run/all", {
        headers: { "x-tariff": "local" },
      })
    ).status(),
    403,
  );
  await guest.goto(url + "/" + sharedLink);
  await guest
    .locator(".spaceReport")
    .getByText("Источники для планёрки")
    .waitFor();
  assert(!(await guest.content()).includes("Какие источники у Сбера?"));
  assert.equal(await guest.locator(".spaceReport .rsLog").count(), 0);
  await guest.getByLabel("Новое исследование").fill("Обзор сводки для команды");
  await guest.getByRole("button", { name: "Запустить в фоне" }).click();
  await guest.locator(".rsFocus .rsState.done").waitFor({ timeout: 18000 });
  const teamId = new URL(guest.url()).hash.split("study=")[1];
  assert(teamId);
  await guest.getByLabel("Поиск в исследованиях").fill("планёрки");
  await guest.locator(".spaceReport").waitFor();
  await capture(guest, "workspace");
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await signup(replay, link, "replay");
  await replay
    .getByRole("alert")
    .filter({ hasText: "недействительна" })
    .waitFor();
  await admin.reload();
  await openProfile(admin);
  await admin
    .getByLabel("Рабочее пространство", { exact: true })
    .selectOption("savings");
  await admin.getByLabel("Роль colleague").selectOption("observer");
  await admin.getByText("Изменения сохранены").waitFor();
  const result = await (await guest.request.get(url + "/api/access")).json();
  assert.deepEqual(result.user.teams, { savings: "observer" });
  await guest.goto(url + "/#research?team=savings&study=" + teamId);
  await guest.reload();
  await guest
    .locator(".rsFocus")
    .getByText("Обзор сводки для команды", { exact: true })
    .waitFor();
  assert.equal(await guest.getByLabel("Новое исследование").count(), 0);
  assert.equal(
    (
      await guest.request.post(url + "/api/research?team=savings", {
        headers: { "x-tariff": "local" },
        data: { question: "Открой сборник" },
      })
    ).status(),
    403,
  );
  await capture(guest, "observer");
  await guest.goto(url + "/#research");
  await guest.reload();
  await guest.getByLabel("Новое исследование").waitFor();
  assert.equal(
    (await (await guest.request.get(url + "/api/research")).json()).items
      .length,
    0,
  );
  await guest.locator(".rsSettings summary").click();
  await guest.getByLabel("Продукт", { exact: true }).selectOption("overnight");
  await guest.getByLabel("Задать сумму и срок").check();
  await guest
    .getByLabel("Источник MCP", { exact: true })
    .selectOption({ index: 1 });
  await guest.getByLabel("Новое исследование").fill("Овернайт в ВТБ");
  await guest.getByRole("button", { name: "Запустить в фоне" }).click();
  await guest.locator(".rsFocus .rsState.done").waitFor({ timeout: 18000 });
  await guest
    .locator(".rsResults .rsNote")
    .filter({ hasText: "Сценарий" })
    .waitFor();
  await guest.locator(".rsSettings summary").click();
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await capture(guest, "research-mobile");
  await guest
    .locator(".rsResults")
    .getByText("Сводка команды для тестовой проверки доступа")
    .waitFor();
  await connector.locator("summary").click();
  admin.once("dialog", (dialog) => dialog.accept());
  await connector.getByText("Отозвать", { exact: true }).click();
  await connector.locator(".acRow").waitFor({ state: "detached" });
  await guest.reload();
  await guest
    .locator(".rsFocus")
    .getByText(/Доступ к источнику MCP отозван/)
    .first()
    .waitFor();
  assert.ok(
    !(await guest.content()).includes(
      "Сводка команды для тестовой проверки доступа",
    ),
  );
  await guest.goto(url + "/#tasks");
  const taskAction = (name) =>
    guest.getByRole("button", { name, exact: true }).click();
  let audioCount = 0;
  guest.on("request", (r) => {
    if (r.url() === url + "/api/audio/transcriptions") audioCount++;
  });
  const prompt = guest.locator("#taskPrompt");
  await prompt.fill(
    "Следи за тарифами РКО у Альфа-Банка и Сбера. Сообщи, если комиссия за перевод физическому лицу превысит 0,2%.",
  );
  await taskAction("Заполнить из текста");
  const feeForm = guest.locator(".taskEditor");
  const feeKind = feeForm.getByLabel("Условие", { exact: true });
  const service = feeForm.getByLabel("Услуга РКО", { exact: true });
  assert.equal(await feeKind.inputValue(), "fee_above");
  assert.equal(await service.inputValue(), "person");
  assert.equal(
    await feeForm.getByLabel("Порог комиссии, %").inputValue(),
    "0.2",
  );
  await feeKind.selectOption("fee_below");
  assert.equal(
    await feeForm.getByLabel("Порог комиссии, %").inputValue(),
    "0.2",
  );
  await service.selectOption("monthly");
  const feeAmount = feeForm.getByLabel("Порог комиссии, ₽/мес.");
  assert.equal(await feeAmount.inputValue(), "");
  await feeAmount.fill("790");
  await feeForm
    .getByLabel("Тарифный пакет", { exact: false })
    .fill("Для бизнеса");
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await capture(guest, "task-fees");
  await feeForm.getByRole("button", { name: "Отменить", exact: true }).click();
  await prompt.fill("Каждое утро сравни индекс РКО для Москвы и Казани");
  await taskAction("Заполнить из текста");
  await guest.getByText(/Выберите один регион для РКО/).waitFor();
  assert.equal(await guest.locator(".taskEditor").count(), 0);
  await prompt.fill("Индекс РКО в Нефтеюганске каждое утро");
  await taskAction("Заполнить из текста");
  const unallocated = guest.locator(".taskEditor");
  await unallocated.getByText(/Укажите город или регион для индекса/).waitFor();
  const locale = unallocated.getByLabel("Регион сравнения");
  assert.equal(await locale.inputValue(), "");
  assert.equal(await locale.evaluate((field) => field.checkValidity()), false);
  await locale.fill("Нефтеюганск");
  assert.equal(await locale.evaluate((field) => field.checkValidity()), true);
  await unallocated
    .getByText(/Укажите город или регион для индекса/)
    .waitFor({ state: "detached" });
  await unallocated
    .getByRole("button", { name: "Отменить", exact: true })
    .click();
  await prompt.fill(
    "Каждое утро сравни индекс РКО в Севастополе для действующего клиента",
  );
  await taskAction("Заполнить из текста");
  const regional = guest.locator(".taskEditor");
  assert.equal(
    await regional.getByLabel("Регион сравнения").inputValue(),
    "Севастополь",
  );
  assert.equal(
    await regional.getByLabel("Клиент", { exact: true }).inputValue(),
    "existing",
  );
  assert.equal(
    (await (await guest.request.get(url + "/api/tasks")).json()).items.length,
    0,
  );
  await regional.getByRole("button", { name: "Отменить", exact: true }).click();
  await prompt.fill(
    "Сравни депозиты Альфы и ВТБ. Сообщай, если ставка ВТБ не ниже 10,5%.",
  );
  await taskAction("Заполнить из текста");
  const metricForm = guest.locator(".taskEditor");
  const metricKind = metricForm.getByLabel("Условие", { exact: true });
  const targetBank = metricForm.getByLabel("Наблюдаемый банк", { exact: true });
  const percent = metricForm.getByLabel("Порог ставки, %");
  const confirmMetric = metricForm.getByRole("button", {
    name: "Подтвердить расписание",
  });
  assert.equal(await targetBank.inputValue(), "vtb");
  assert.equal(await metricKind.inputValue(), "rate_at_least");
  assert.equal(await percent.inputValue(), "10.5");
  assert.equal(await targetBank.locator("option").count(), 3);
  await percent.fill("8.125");
  await metricKind.selectOption("rate_below");
  assert.equal(await targetBank.inputValue(), "vtb");
  assert.equal(await percent.inputValue(), "8.125");
  await metricKind.selectOption("rank_enter");
  assert.equal(await targetBank.inputValue(), "vtb");
  assert.equal(await confirmMetric.isDisabled(), true);
  await metricForm.getByLabel("Граница топа").fill("1");
  await metricKind.selectOption("rank");
  assert.equal(await metricForm.getByLabel("Граница топа").inputValue(), "1");
  assert.equal(await confirmMetric.isEnabled(), true);
  await metricForm
    .getByRole("button", { name: "Отменить", exact: true })
    .click();
  await prompt.fill(
    "Сравни депозиты Альфы и ВТБ. Сообщай, если ставка ниже 10,5%.",
  );
  await taskAction("Заполнить из текста");
  assert.equal(await metricKind.inputValue(), "changed");
  assert.equal(await confirmMetric.isDisabled(), true);
  await metricForm.getByLabel("Сообщать о любом изменении материалов").check();
  assert.equal(await confirmMetric.isEnabled(), true);
  await metricKind.selectOption("rate_below");
  assert.equal(await targetBank.inputValue(), "");
  assert.equal(await percent.inputValue(), "");
  assert.equal(await confirmMetric.isDisabled(), true);
  await targetBank.selectOption("vtb");
  await percent.fill("10.5");
  assert.equal(await confirmMetric.isEnabled(), true);
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await capture(guest, "task-limits");
  await metricForm
    .getByRole("button", { name: "Отменить", exact: true })
    .click();
  for (const pct of ["0,2", "2"]) {
    const dictated =
      "Проверь тарифы проколу Альфа-банк и Сберра. Сообщи, если комиссия за перевод физическому лицу превысит " +
      pct +
      "%.";
    const corrected = speechHints(speechHints(dictated)[0].next)[0].next;
    assert.equal(
      corrected,
      "Проверь тарифы по РКО у Альфа-Банка и Сбера. Сообщи, если комиссия за перевод физическому лицу превысит " +
        pct +
        "%.",
    );
  }
  assert.equal(
    speechHints("Тарифы проколу Альфа-Банка")[0].next,
    "Тарифы по РКО у Альфа-Банка",
  );
  for (const text of ["вернет", "вернёт", "верный"]) {
    const raw = `В 9 часов 30 минут, сравнивая ${text} на 50,25 миллионов рублей у конкурентов.`;
    const [suggestion] = speechHints(raw);
    assert.equal(
      suggestion.next,
      "В 9 часов 30 минут, сравнивай овернайт на 50,25 миллионов рублей у конкурентов.",
    );
  }
  for (const literal of [
    "Договор относится к проколу покрытия.",
    "Сравнивая вернет на 5 миллионов рублей.",
    "Сравнивая вернёт ли банк комиссию у конкурентов.",
    "Банк вернет на 20 млн рублей больше, чем конкуренты.",
    "Сравнивая верный курс, проверь тарифы у конкурентов.",
    "Проверь тарифы по проколу колеса",
  ]) {
    assert.deepEqual(speechHints(literal), []);
  }
  assert.equal(
    speechHints(
      "Сравнивая верный на 50 миллионов рублей у основных конкурентов.",
    )[0].next,
    "сравнивай овернайт на 50 миллионов рублей у основных конкурентов.",
  );
  let voiceExample =
    "Каждый будний день в 9 часов 30 минут, сравнивая вернейт на 50 миллионов рублей у основных конкурентов. Сообщай, если Альфа выпадет из стройки.";
  assert.equal(
    speechHints("Комиссия 0,2% или 2%? Удали значение из строки").length,
    0,
  );
  assert.equal(speechHints(voiceExample).length, 2);
  voiceExample = speechHints(speechHints(voiceExample)[0].next)[0].next;
  assert.match(voiceExample, /овернайт на 50 миллионов/);
  assert.match(voiceExample, /из тройки/);
  await prompt.fill(voiceExample);
  await taskAction("Заполнить из текста");
  const group = guest.getByLabel("Группа сравнения", { exact: true });
  assert.equal(await group.inputValue(), "key");
  const field = guest.getByLabel("Время запуска");
  assert.equal(await field.inputValue(), "09:30");
  await field.fill("10:00");
  assert.equal(await group.inputValue(), "key");
  assert.equal(
    await guest.getByLabel("Условие", { exact: true }).inputValue(),
    "rank",
  );
  assert.equal(
    Number(await guest.getByLabel("Сумма размещения").inputValue()),
    50000000,
  );
  await guest
    .getByLabel("Уведомлять в Радаре", { exact: true })
    .selectOption("always");
  assert.equal(await field.inputValue(), "10:00");
  await guest
    .locator(".taskEditor")
    .getByRole("button", { name: "Отменить", exact: true })
    .click();
  await prompt.fill("Исходный текст");
  await taskAction("Диктовать");
  await guest.locator(".voiceStop").waitFor();
  await taskAction("Отменить диктовку");
  assert.equal(await prompt.inputValue(), "Исходный текст");
  assert.equal(audioCount, 0);
  await prompt.fill("");
  await taskAction("Диктовать");
  await guest
    .locator(".voiceStop span")
    .filter({ hasText: /0:0[1-9]/ })
    .waitFor();
  await capture(guest, "voice");
  await guest.locator(".voiceStop").click();
  await guest.getByRole("button", { name: "Отменить вставку" }).waitFor();
  const recognized = await prompt.inputValue();
  assert.match(recognized, /на 45 дней/);
  assert.equal(
    (await (await guest.request.get(url + "/api/tasks")).json()).items.length,
    0,
  );
  await taskAction("Отменить вставку");
  assert.equal(await prompt.inputValue(), "");
  await prompt.fill(recognized.replace("Сбера", "Сбербанка"));
  await taskAction("Диктовать");
  await guest
    .locator(".voiceStop span")
    .filter({ hasText: /0:0[1-9]/ })
    .waitFor();
  await guest.locator(".voiceStop").click();
  await guest
    .locator(".voiceControl [role=alert]")
    .filter({ hasText: "Речь не распознана" })
    .waitFor();
  assert.equal(audioCount, 2);
  assert.equal(
    await prompt.inputValue(),
    recognized.replace("Сбера", "Сбербанка"),
  );

  await taskAction("Заполнить из текста");
  assert.equal(
    Number(await guest.getByLabel("Сумма размещения").inputValue()),
    2500000,
  );
  assert.equal(await guest.getByLabel("Срок, дней").inputValue(), "45");
  assert.equal(await guest.getByLabel("Время запуска").inputValue(), "08:30");
  const future = new Date(Date.now() + 6 * 3600000).toISOString().slice(11, 16);
  await guest.getByLabel("Время запуска").fill(future);
  await guest
    .getByLabel("Название задания")
    .fill("Утреннее сравнение депозитов");
  const notify = guest.getByLabel("Уведомлять в Радаре", { exact: true });
  await notify.selectOption("condition");
  await guest
    .getByLabel("Условие", { exact: true })
    .selectOption("page_minimum");
  await guest
    .getByLabel("Открытая страница для анализа")
    .fill("https://example.org/business/");
  assert.equal(await guest.getByLabel("Время запуска").inputValue(), future);
  await guest.getByLabel("Открытая страница для анализа").fill("");
  await notify.selectOption("silent");
  await capture(guest, "task-draft");
  await taskAction("Сохранить черновик");
  await guest.locator(".taskSummary .taskState.draft").waitFor();
  const taskUrl =
    url +
    "/api/tasks/" +
    new URLSearchParams(guest.url().split("?")[1]).get("task");
  const savedDraft = await (await guest.request.get(taskUrl)).json();
  assert.equal(savedDraft.task.notify, "silent");
  assert.equal(savedDraft.next, null);
  assert.deepEqual(savedDraft.history, []);
  assert.equal((await admin.request.get(taskUrl)).status(), 404);
  await taskAction("Открыть черновик");
  assert.equal(await guest.getByLabel("Время запуска").inputValue(), future);
  await taskAction("Подтвердить расписание");
  await taskAction("Приостановить");
  await taskAction("Возобновить");
  await taskAction("Приостановить");
  await guest.locator(".taskSummary .taskState.paused").waitFor();
  await taskAction("Пустая форма");
  await guest.getByLabel("Название задания").fill("События банка");
  await guest.getByLabel("Цель исследования").fill("Какие новости у Сбера?");
  await taskAction("Подтвердить и запустить");
  await guest
    .locator(".taskSummary h2")
    .filter({ hasText: "События банка" })
    .waitFor();
  await guest.reload();
  await guest
    .locator(".taskSummary .taskState.completed")
    .waitFor({ timeout: 25000 });
  await guest.locator(".taskDelivery .rsNext").waitFor();
  await guest
    .locator(".taskDelivery")
    .getByText(/в доступных источниках нет публикаций/)
    .waitFor();
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await guest.locator(".taskHistory").scrollIntoViewIfNeeded();
  await capture(guest, "tasks");
  await guest
    .locator(".taskDelivery")
    .getByRole("link", { name: "Открыть исследование" })
    .click();
  await guest.locator(".rsFocus .rsState.done").waitFor();
  await guest.goto(url + "/#inbox");
  const selector = guest.getByRole("button", { name: /^Сайты банков 1$/ });
  await selector.click();
  const site = guest
    .locator(".inboxItem")
    .filter({ hasText: "Депозит с плавающей ставкой" });
  assert.equal(await guest.locator(".inboxItem").count(), 1);
  assert.match(await site.innerText(), /до 10,05% → до 10,75% годовых/);
  assert.match(
    await site.innerText(),
    /Сверьте действующие условия со сборником/,
  );
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await site.scrollIntoViewIfNeeded();
  await capture(guest, "site");
  await site.getByRole("button", { name: "Сравнить редакции" }).click();
  const panel = guest.locator("dialog .pageVersion");
  await panel.locator(".priorText").waitFor();
  assert.match(await panel.locator(".priorText").innerText(), /10,05%/);
  assert.match(await panel.locator(".currentText").innerText(), /10,75%/);
  await capture(guest, "site-diff");
  await panel.getByRole("button", { name: /Предыдущая редакция/ }).click();
  await panel.locator(".termsText").filter({ hasText: "10,05%" }).waitFor();
  assert.doesNotMatch(await panel.innerText(), /10,75%/);
  await guest
    .locator("dialog")
    .getByRole("button", { name: "Закрыть" })
    .click();
  await site.getByRole("button", { name: "Вернуть в непрочитанные" }).waitFor();
  await guest.reload();
  await site.getByRole("button", { name: "Вернуть в непрочитанные" }).waitFor();
  const other = await (await admin.request.get(url + "/api/inbox")).json();
  assert.ok(
    other.items.some((entry) => entry.kind === "site" && !entry.readAt),
  );
  await guest.goto(url + "/#history");
  await guest.getByRole("button", { name: /^На сайтах банков/ }).click();
  const siteView = guest.locator(".webChanges");
  await siteView.getByLabel("Поиск по изменениям сайтов").fill("СБЕР 10.75");
  assert.equal(await siteView.locator(".webNote").count(), 1);
  await siteView.locator(".webNote").click();
  await guest
    .locator(".pageVersion .currentText")
    .filter({ hasText: "10,75%" })
    .waitFor();
  await guest.keyboard.press("Escape");
  await siteView.getByRole("button", { name: "Подтверждённые тарифы" }).click();
  await guest
    .getByRole("heading", { name: "Изменения тарифов", exact: true })
    .waitFor();
  await guest.goto(url + "/#inbox");
  const message = guest
    .locator(".inboxItem")
    .filter({ hasText: "События банка" });
  await message
    .getByRole("button", { name: "Отметить прочитанным", exact: true })
    .waitFor();
  await guest.getByLabel("Поиск по уведомлениям").fill("События банка");
  assert.equal(await guest.locator(".inboxItem").count(), 1);
  assert.equal(
    await guest.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
  );
  await capture(guest, "inbox");
  await message
    .getByRole("button", { name: "Отметить прочитанным", exact: true })
    .click();
  await message
    .getByRole("button", { name: "Вернуть в непрочитанные" })
    .waitFor();
  await guest.reload();
  await message
    .getByRole("button", { name: "Вернуть в непрочитанные" })
    .click();
  await guest.getByLabel("Только непрочитанные").check();
  await message.getByRole("button", { name: "Открыть результат" }).click();
  await guest.locator(".taskDelivery .rsNext").waitFor();
  assert.match(guest.url(), /run=[0-9a-f]{32}/);
  const afterOpen = await (await guest.request.get(url + "/api/inbox")).json();
  assert.ok(afterOpen.items.find((x) => x.title === "События банка").readAt);
  await guest.goto(url + "/#tasks");
  await prompt.fill("Что изменилось на сайте Сбера по депозитам?");
  await taskAction("Заполнить из текста");
  const watchForm = guest.locator(".taskEditor");
  await watchForm
    .locator(".taskMore > summary")
    .filter({ hasText: "Источники и инструменты" })
    .click();
  assert.equal(
    await watchForm
      .getByLabel("Изменения на сайтах банков", { exact: true })
      .isChecked(),
    true,
  );
  await taskAction("Подтвердить и запустить");
  const siteReport = guest
    .locator(".taskDelivery .rsSource")
    .filter({ hasText: "Наблюдение на сайте" });
  await siteReport.waitFor({ timeout: 25000 });
  assert.match(await siteReport.innerText(), /до 10,05% → до 10,75% годовых/);
  await siteReport.getByRole("button", { name: "Сравнить редакции" }).click();
  await guest
    .locator("dialog .priorText")
    .filter({ hasText: "10,05%" })
    .waitFor();
  await guest.keyboard.press("Escape");
  await guest
    .getByRole("button", { name: "Спросить агента", exact: true })
    .first()
    .click();
  const archiveAnswer = guest.locator("dialog[open]");
  await archiveAnswer
    .getByRole("button", {
      name: "Что изменилось на сайте Сбера по депозитам?",
    })
    .click();
  await archiveAnswer
    .locator(".answer")
    .filter({ hasText: "до 10,05% → до 10,75% годовых" })
    .waitFor();
  await archiveAnswer
    .getByRole("button", { name: "Сравнить редакции [1]" })
    .click();
  await guest
    .locator("dialog .currentText")
    .filter({ hasText: "10,75%" })
    .waitFor();
  await guest.keyboard.press("Escape");
  await archiveAnswer
    .getByRole("button", { name: "Сохранить личный черновик" })
    .click();
  await guest.locator(".taskSummary .taskState.draft").waitFor();
  const newWatchUrl =
    url +
    "/api/tasks/" +
    new URLSearchParams(guest.url().split("?")[1]).get("task");
  const futureWatch = await (await guest.request.get(newWatchUrl)).json();
  assert.equal(futureWatch.next, null);
  assert.deepEqual(futureWatch.history, []);
  assert.deepEqual(futureWatch.task.sources, ["sites"]);
  assert.deepEqual(futureWatch.task.products, ["deposit"]);
  assert.deepEqual(futureWatch.task.banks, ["sber"]);
  assert.equal(futureWatch.task.when.kind, "event");
  assert.equal((await admin.request.get(newWatchUrl)).status(), 404);
  await guest.goto(url + "/#news");
  const phraseWatch = "Изменения в тарифах";
  const newsQuery = guest.getByRole("textbox", {
    name: "Поиск в архиве Market Watch",
  });
  await newsQuery.fill(phraseWatch);
  await newsQuery.press("Enter");
  const newsMonitor = guest.locator(".newsMonitor");
  await newsMonitor.locator("summary").click();
  await newsMonitor
    .getByRole("button", { name: "Сохранить личный черновик" })
    .click();
  await guest.locator(".taskSummary .taskState.draft").waitFor();
  const personalUrl =
    url +
    "/api/tasks/" +
    new URLSearchParams(guest.url().split("?")[1]).get("task");
  assert.notEqual(personalUrl, newWatchUrl);
  const personalNews = await (await guest.request.get(personalUrl)).json();
  assert.equal(personalNews.next, null);
  assert.deepEqual(personalNews.history, []);
  assert.equal(personalNews.status, "draft");
  assert.deepEqual(personalNews.task.newsFilter, {
    phrase: phraseWatch,
    topic: "main",
  });
  assert.deepEqual(personalNews.task.products, []);
  assert.deepEqual(personalNews.task.sources, ["news"]);
  assert.equal(personalNews.task.condition.kind, "news");
  assert.equal((await admin.request.get(personalUrl)).status(), 404);
  await guest.goto(url + "/#indices");
  const ixGroup = guest.getByLabel("Группа сравнения", { exact: true });
  await guest.locator(".ixStats").waitFor();
  await taskAction("Создать группу");
  await guest.getByLabel("Название группы").fill("Сравнение Север");
  await taskAction("Снять выбор конкурентов");
  await guest.locator(".ixChecks").getByLabel("Сбер", { exact: true }).check();
  await guest
    .locator(".ixChecks")
    .getByLabel("Т-Банк", { exact: true })
    .check();
  await taskAction("Сохранить группу");
  await guest
    .locator(".ixResults")
    .getByText(/Сравнение Север/)
    .waitFor();
  const id = await ixGroup.inputValue();
  assert.match(id, /^[a-f0-9]{32}$/);
  assert.equal(await guest.locator(".ixBanks tbody tr").count(), 3);
  assert.match(await guest.locator(".ixStats").innerText(), /1\s*050\s*₽/);
  const ownGroup = (
    await (await guest.request.get(url + "/api/comparison-groups")).json()
  ).groups.find((x) => x.id === id);
  const ownerGroups = (
    await (await admin.request.get(url + "/api/comparison-groups")).json()
  ).groups;
  assert.ok(!ownerGroups.find((x) => x.id === id));
  assert.deepEqual(ownGroup.banks, ["alfa", "sber", "tbank"]);
  await guest.locator(".ixStats").scrollIntoViewIfNeeded();
  await capture(guest, "group");
  assert.ok(
    await guest.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await guest.locator(".ixResults .ixTo").click();
  await guest.locator("table.matrix thead th:nth-child(4)").waitFor();
  assert.equal(await guest.locator("table.matrix thead th").count(), 4);
  await guest.locator(".ixMatrixSummary").waitFor();
  assert.match(
    await guest.locator(".ixMatrixSummary").innerText(),
    /Медиана\s+1\s*050\s*₽/u,
  );
  await guest.goto(url + "/#research");
  await guest
    .getByLabel("Новое исследование")
    .fill("Покажи месячную стоимость обслуживания");
  await guest.locator(".rsAsk .rsSettings>summary").click();
  await guest.getByLabel("Продукт", { exact: true }).selectOption("rko");
  await guest.getByLabel("Группа сравнения в исследовании").selectOption(id);
  await guest.getByLabel("Рассчитать стоимость РКО по портрету").check();
  await guest.getByLabel("Дней в периоде").fill("2");
  await guest.getByLabel("Лимит шагов").selectOption("1");
  await taskAction("Запустить в фоне");
  const output = guest.locator(".rsResults .ixReport");
  await output.waitFor({ timeout: 15000 });
  assert.match(await output.innerText(), /Сравнение Север/);
  assert.match(await output.innerText(), /1\s*050\s*₽/);
  assert.equal(
    await output.locator("tbody tr").first().locator("td").nth(2).innerText(),
    "95",
  );
  await guest.goto(url + "/#tasks");
  await taskAction("Пустая форма");
  await guest.getByLabel("Название задания").fill("Месяц РКО");
  await guest.getByLabel("Цель исследования").fill("Сравнить стоимость РКО");
  await guest.locator(".taskChecks").getByLabel("РКО", { exact: true }).check();
  await group.selectOption(id);
  await guest.getByLabel("Рассчитать стоимость РКО по портрету").check();
  await guest.getByLabel("Дней в периоде").fill("2");
  await taskAction("Подтвердить и запустить");
  await guest.locator(".taskDelivery .ixReport").waitFor({ timeout: 18000 });
  assert.match(
    await guest.locator(".taskDelivery .ixReport").innerText(),
    /1\s*050\s*₽/,
  );
  const ixTask =
    url +
    "/api/tasks/" +
    new URLSearchParams(guest.url().split("?")[1]).get("task");
  await guest.goto(url + "/#indices");
  await ixGroup.selectOption(id);
  await taskAction("Изменить");
  await guest
    .locator(".ixChecks")
    .getByLabel("Т-Банк", { exact: true })
    .uncheck();
  await taskAction("Сохранить группу");
  await guest
    .locator(".ixResults")
    .getByText(/Сравнение Север.*2 из 2/)
    .waitFor();
  assert.deepEqual(
    (await (await guest.request.get(ixTask)).json()).task.banks,
    ownGroup.banks,
  );
  await taskAction("Изменить");
  await taskAction("В архив");
  await taskAction("Подтвердить удаление");
  await guest
    .locator(".ixResults")
    .getByText(/Весь рынок/)
    .waitFor();
  assert.equal(await ixGroup.locator('option[value="' + id + '"]').count(), 0);
  assert.deepEqual(
    (await (await guest.request.get(ixTask)).json()).task.banks,
    ownGroup.banks,
  );
  console.log("Подборки · график, матрица, исследование, поручение и архив OK");
  const remove = await admin.request.post(url + "/api/access/membership", {
    headers: { "x-tariff": "local" },
    data: { team: "savings", account: result.user.id, role: null },
  });
  assert.equal(remove.status(), 200);
  for (const path of [
    "research/shared/" + sharedId,
    "research/" + teamId,
    "research?team=savings&q=test",
  ]) {
    assert.equal((await guest.request.get(url + "/api/" + path)).status(), 404);
  }
  await guest.goto(url + "/" + sharedLink);
  await guest
    .getByRole("alert")
    .filter({ hasText: "недоступен" })
    .first()
    .waitFor();
  assert(!(await guest.content()).includes("Источники для планёрки"));
  assert.deepEqual(errors, []);
  console.log(
    "Доступ · приглашение, мобильная активация, повторный вход по ссылке и смена прав OK",
  );
} catch (error) {
  await capture(admin, "failed-admin");
  await capture(guest, "failed-guest");
  throw error;
} finally {
  await browser.close();
}
