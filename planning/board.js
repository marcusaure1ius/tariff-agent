let data = JSON.parse(document.getElementById("snapshot").textContent);
const $ = (s) => document.querySelector(s);
const names = {
  overview: "Обзор",
  map: "Дорожная карта",
  board: "Канбан",
  releases: "Релизы",
  quality: "Приёмка",
};
const labels = {
  todo: "Бэклог",
  ready: "К разработке",
  doing: "В работе",
  review: "Проверка",
  done: "Завершено",
};
const results = {
  pass: "Пройдено",
  success: "Пройдено",
  fail: "Ошибка",
  failure: "Ошибка",
  cancelled: "Отменено",
  running: "В работе",
  queued: "В очереди",
  in_progress: "В работе",
};
const esc = (v) =>
  String(v ?? "").replace(
    /[<>&"']/g,
    (c) =>
      ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icon = (n) =>
  `<svg class="icon" aria-hidden="true"><use href="#${n}"/></svg>`;
const date = (t) =>
  t
    ? new Date(t).toLocaleString("ru-RU", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Europe/Moscow",
      }) + " МСК"
    : "—";
const link = (path, label) =>
  `<a href="https://github.com/${esc(data.repo)}${esc(path)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
const stageLink =
  '<a class="link stage-link" href="https://radar-test.aimolniya.ru/" target="_blank" rel="noopener noreferrer">Тестовый стенд ↗</a>';
const task = (id) => data.tasks.find((t) => t.id === id);
function pending(t) {
  const ref = data.github.tasks?.[t.id];
  return !ref?.conflict && (!ref?.issue || ref.remote !== t.status);
}
const done = (list) => list.filter((t) => t.status === "done").length;
const pill = (s, txt) =>
  `<span class="pill ${esc(s)}"><i class="dot"></i>${esc(txt || labels[s] || results[s] || s)}</span>`;
const state = (t) =>
  t.blocker ? pill("blocked", "Блокировка") : pill(t.status);
const empty = (t) => `<div class="empty">${esc(t)}</div>`;
const meter = (ts) =>
  `<div class="progress"><span style="width:${(done(ts) / (ts.length || 1)) * 100}%"></span><span class="run" style="width:${(ts.filter((t) => ["doing", "review"].includes(t.status)).length / (ts.length || 1)) * 100}%"></span></div>`;
let view = Object.hasOwn(names, location.hash.slice(1))
    ? location.hash.slice(1)
    : "overview",
  version = "",
  epic = "",
  selected = "";
function selectedRows() {
  const needle = $("#q").value.trim().toLowerCase();
  return data.tasks.filter(
    (t) =>
      (!version || version === t.version) &&
      (!epic || epic === t.epic) &&
      [
        t.id,
        t.title,
        t.version,
        data.epics[t.epic],
        t.source,
        t.blocker,
        ...t.criteria,
      ]
        .join(" ")
        .toLowerCase()
        .includes(needle),
  );
}
function item(t) {
  return `<button class="row" data-id="${t.id}"><code>${t.id}</code><span class="grow"><b>${esc(t.title)}</b>${t.blocker ? `<em>${esc(t.blocker)}</em>` : ""}</span>${state(t)}</button>`;
}
function dep(id) {
  const t = task(id);
  return `<button data-id="${t.id}" class="${t.status}" title="${esc(t.title)}">${t.id}${t.status === "done" ? " ✓" : ""}</button>`;
}
function radar(ts) {
  const n = ts.length;
  return `<svg class="scope" viewBox="0 0 320 320" aria-label="Прогресс текущей версии ${done(ts)} из ${n}">
 <defs><linearGradient id="sweep" x1="0" x2="1" y1="0" y2="1"><stop stop-color="#84e1c6" stop-opacity=".6"/><stop offset="1" stop-color="#84e1c6" stop-opacity=".01"/></linearGradient></defs>
 <g transform="translate(160 160)" fill="none" stroke="currentColor" opacity=".24">${[47, 80, 130, 158].map((r) => `<circle r="${r}"></circle>`).join("")}<path d="M-160 0h320M0 -160v320M-115 -115l230 230M115 -115l-230 230"/></g>
 <path fill="url(#sweep)" d="M160 160 275 45A162 162 0 0 1 320 160Z"/><path stroke="currentColor" d="M160 160 275 45"/>
 <circle cx="160" cy="160" r="47" fill="#183e55" stroke="#68bca9" stroke-opacity=".45"/>
 ${ts.map((t, i) => `<path d="M160 57a103 103 0 0 1 ${103 * Math.sin(((2 * Math.PI) / n) * 0.91)} ${103 * (1 - Math.cos(((2 * Math.PI) / n) * 0.91))}" stroke="${t.status === "done" ? "#84e1c6" : t.status === "doing" ? "white" : "#6694a4"}" stroke-width="8" fill="none" transform="rotate(${90 + (i * 360) / n} 160 160)"/>`).join("")}
 <text x="160" y="167" font-size="21" text-anchor="middle">${done(ts)}/${n}</text></svg>`;
}
function sweepIncidents(incidents) {
  const labels = {
    collector: "Сборщик",
    processor: "Обработчик",
    speech: "Распознавание речи",
    agent: "Агент",
    browser: "Браузер",
    db: "База",
    web: "Веб-приложение",
  };
  const count = {
    oomKill: "Процессов завершено из-за нехватки памяти",
    restarts: "Перезапусков контейнера",
  };
  return incidents
    .filter(
      (r) =>
        r &&
        Object.hasOwn(labels, r.service) &&
        Object.hasOwn(count, r.event) &&
        Number.isSafeInteger(r.count) &&
        r.count > 0,
    )
    .map(
      (r) =>
        `<p class="runError"><b>${esc(labels[r.service])}</b> · ${esc(count[r.event])} · ${r.count}</p>`,
    )
    .join("");
}
function sweepProgress(state) {
  const p = state.sweepProgress;
  if (
    !p ||
    state.statuses.runtime_load !== "missing" ||
    !Number.isSafeInteger(p.done) ||
    !Number.isSafeInteger(p.total) ||
    p.total <= 0 ||
    p.done < 0 ||
    p.done > p.total ||
    typeof p.measuredAt !== "string" ||
    !Number.isFinite(Date.parse(p.measuredAt)) ||
    !Array.isArray(p.incidents)
  )
    return "";
  return `<section class="manualSweep" aria-label="Ход обхода на тесте">
    <div class="split"><b>Обход под нагрузкой</b><span>${p.done} из ${p.total}</span></div>
    <div class="progress" aria-hidden="true"><span class="run" style="width:${(100 * p.done) / p.total}%"></span></div>
    <p>Обработано источников · ${p.done} из ${p.total} (банки и ленты)</p>
    <p class="source">Снимок на ${esc(date(p.measuredAt))}. Итогового отчёта пока нет.</p>
    ${sweepIncidents(p.incidents)}
  </section>`;
}
function sweepDetails(state) {
  const s = state.sweep;
  if (
    !s ||
    !["pass", "fail"].includes(state.statuses.runtime_load) ||
    ![s.read, s.errors, s.total, s.seconds].every(
      (n) => Number.isSafeInteger(n) && n >= 0,
    ) ||
    s.total !== s.read + s.errors ||
    s.total === 0 ||
    ![s.idle, s.active].every((n) => Number.isFinite(n) && n > 0) ||
    !Array.isArray(s.incidents)
  )
    return "";
  const seconds = (n) =>
    n.toLocaleString("ru-RU", { maximumFractionDigits: 3 }) + " с";
  const details = sweepIncidents(s.incidents);
  return `<section class="manualSweep" aria-label="Контрольный обход на тесте">
    <div class="split"><b>Обход под нагрузкой</b><span>${Math.floor(s.seconds / 60)} мин ${s.seconds % 60} с</span></div>
    <p>Прочитано ${s.read} из ${s.total} адресов · Ошибок ${s.errors}</p>
    <p>Семь параллельных запросов · без сбора ${seconds(s.idle)}, во время сбора ${seconds(s.active)}</p>
    ${details}
    ${state.statuses.runtime_load === "fail" ? '<b class="runError">Проверка не пройдена</b>' : "<b>Проверка нагрузки пройдена</b>"}
  </section>`;
}

const directions = {
  rko: "РКО",
  savings: "Накопительные счета",
  deposit: "Депозиты",
  overnight: "Овернайт",
  tax: "Налоговые копилки",
};
const indicators = {
  numbers: "Числа и единицы",
  mapping: "Сопоставление условий",
  extraction: "Полнота извлечения",
  changes: "Выявление изменений",
  news_precision: "Точность Market Watch",
  news_recall: "Полнота Market Watch",
};
function coveragePanel(sample) {
  const head =
    '<section class="panel reach" aria-label="Покрытие источников"><h2>Покрытие источников</h2>';
  if (sample?.state !== "present")
    return `${head}<p class="context">${sample?.state === "invalid" ? "Отчёт неполный или относится к другой сборке. Нужна повторная сверка." : "Для этой сборки ещё нет снимка с тестового стенда."}</p></section>`;
  const columns = [
    "Со ссылкой",
    "Для сравнения",
    "Прочитано",
    "Ошибки",
    "Осталось",
    "Сигналы",
    "Сверки",
  ];
  const item = (v, total) => `<b>${esc(v)}</b> <span>/ ${esc(total)}</span>`;
  return `${head}<p class="context">20 банков · ${esc(date(sample.at))}</p>
  <table><thead><tr><th scope="col">Направление</th>${columns.map((s) => `<th scope="col">${s}</th>`).join("")}</tr></thead><tbody>
  ${Object.entries(directions)
    .map(([k, title]) => {
      const r = sample.rows[k];
      return `<tr><th scope="row">${title}</th>${[item(r.sourced, 20), item(r.comparable, 20), item(r.read, r.links), esc(r.errors), esc(r.links - r.read - r.errors), esc(r.news), r.checks ? item(r.passed, r.checks) : "—"].map((v, i) => `<td data-label="${columns[i]}" class="${(i === 3 && r.errors > 0) || (i === 6 && r.passed < r.checks) ? "warn" : ""}">${v}</td>`).join("")}</tr>`;
    })
    .join("")}</tbody></table>
  <p class="context">Для сравнения подходят банки с подтверждёнными условиями на дату снимка. В «Осталось» входят отложенные адреса и ссылки без результата. Один адрес может относиться к разным продуктам. Сверки показывают результат на знакомых примерах.</p>
  <div class="pressSummary"><strong>Market Watch</strong> · ${esc(sample.selected)} сигналов из ${esc(sample.total)} публикаций. Объяснение отбора есть у ${esc(sample.explained)}. Новость может касаться нескольких продуктов.</div></section>`;
}
function independentPanel(q) {
  const result = q.independent;
  const notes = {
    unsealed:
      "Независимая выборка ещё не утверждена. Сначала эксперты проверяют спорные случаи и часть совпавших ответов моделей.",
    absent: "Выборка утверждена. На этой сборке ещё нет данных для проверки.",
    invalid:
      "Проверка выборки не завершилась. Для этой сборки требуется повторная оценка.",
    measured:
      "Раскройте показатель, чтобы увидеть результат каждого направления.",
  };
  const measured = result.state === "measured";
  const reading = (key, k) => {
    const v = measured ? result.rows[k][key] : null;
    return typeof v?.ratio === "number" ? v : null;
  };
  const keys = Object.keys(indicators);
  const products = Object.keys(directions);
  const all = keys
    .flatMap((key) => products.map((k) => reading(key, k)))
    .filter(Boolean);
  const passed = all.filter((v) => v.passed).length;
  const fields = keys.map((key) => {
    const spec = q.limits[key];
    const records = products.map((k) => reading(key, k));
    const seen = records.filter(Boolean).length;
    const accepted = records.filter((v) => v?.passed).length;
    const rows = products.map((k, i) => {
      const m = records[i];
      const value = !m
        ? "Не измерено"
        : (100 * m.ratio).toLocaleString("ru-RU", {
            maximumFractionDigits: 3,
          }) + " %";
      const size = !m
        ? ""
        : `<span>${esc(m.total)} наблюдений · ${esc(m.clusters)} групп · эффективный объём ${Math.floor(m.effective)}</span>`;
      const state = !m
        ? ""
        : m.passed
          ? "Пройдено"
          : m.deficit > 0
            ? `Не хватает ${esc(m.deficit)}`
            : "Ниже порога";
      return `<div class="measure"><div><b>${directions[k]}</b>${size}</div><div>${value}${state ? `<span class="${m.passed ? "pass" : "warn"}">${state}</span>` : ""}</div></div>`;
    });
    return `<details data-rel="qa-${key}"><summary><strong>${indicators[key]}</strong><span>от ${esc(spec.threshold)} %</span><span>от ${esc(spec.minimum)}</span><b class="${accepted === 5 ? "pass" : seen ? "warn" : ""}">${seen ? `${accepted} из 5` : "—"}</b></summary><div class="readings">${rows.join("")}</div></details>`;
  });
  return `<section class="panel thresholds" aria-label="Независимая оценка"><h2>Независимая оценка</h2>
 <p class="context">Измерено ${all.length} из ${keys.length * products.length} · ${all.length ? `пройдено ${passed}` : "точность пока неизвестна"}</p>
 <p class="seal">${esc(notes[result.state] || notes.invalid)}</p>
 <div class="metricHead"><span>Показатель</span><span>Порог</span><span>Объём</span><span>Прошли</span></div>${fields.join("")}
 <p class="context">Каждый порог и минимальный объём применяются отдельно к пяти направлениям. Повторы из одной редакции уменьшают эффективный объём. Прочерк означает, что измерения пока нет.</p></section>`;
}
function reviewsPanel() {
  const packet = data.github?.reviews;
  const topics = {
    first: "Market Watch · первая выборка",
    topics: "Market Watch · тематическая выборка",
    ubrr: "УБРиР · сборники РКО",
    vtb: "ВТБ · плата за обслуживание",
    bspb: "Банк «Санкт-Петербург» · услуги и комиссии",
    rates: "ВБ Банк · ставки",
    terms: "ВБ Банк · условия договоров",
  };
  const pairs = Object.entries(packet?.byType || {});
  const valid = (n) => Number.isSafeInteger(n) && n > 0 && n < 1000000;
  if (
    !pairs.length ||
    !valid(packet.forms) ||
    packet.forms < pairs.length ||
    !valid(packet.cards) ||
    pairs.some(([key, n]) => !Object.hasOwn(topics, key) || !valid(n)) ||
    pairs.reduce((n, entry) => n + entry[1], 0) !== packet.cards
  )
    return "";
  const jump =
    location.protocol === "file:"
      ? '<a class="link" href="../data/qa-reviews.html" target="_blank" rel="noreferrer noopener">Открыть список форм</a>'
      : "Сводный файл в папке проекта <code>data/qa-reviews.html</code>";
  return `<section class="panel reviewsPanel"><h2>Экспертная сверка</h2>
    <p class="context">Форм · ${packet.forms} &nbsp; Карточек · ${packet.cards}</p>
    <dl>${Object.entries(topics)
      .filter(([k]) => packet.byType[k])
      .map(([k, t]) => `<div><dt>${t}</dt><dd>${packet.byType[k]}</dd></div>`)
      .join("")}</dl>
    <p>${jump}</p>
    <p class="context">Один материал может встретиться в нескольких карточках. Ответы и документы остаются в локальных формах. Здесь показан объём работы. Он не влияет на оценку качества.</p>
  </section>`;
}

function quality() {
  const t = data.github?.technical;
  if (!t?.quality || !/^[a-f0-9]{40}$/.test(t.revision))
    return `<section class="panel"><h2>Нет отчёта о качестве</h2><p>После первой сверки здесь появятся результаты по каждому направлению.</p></section>${technicalPanel()}`;
  const q = t.quality;
  return `<div class="acceptance"><div class="qaStamp"><span>Сборка ${link("/commit/" + t.revision, t.revision.slice(0, 12))} · ${esc(date(t.at))}</span>${stageLink}</div>
 ${coveragePanel(q.coverage)}
 <div class="qaColumns"><div>${independentPanel(q)}${reviewsPanel()}<section class="panel decision"><h2>Решение о выпуске</h2><p>Выпуск требует всех технических проверок, независимой оценки и личного подтверждения владельца.</p><button class="link" data-id="REL-001">Критерии выпуска ${icon("arrow")}</button></section></div>${technicalPanel()}</div></div>`;
}

function installedReport(state, checks) {
  const prefix = data.github?.deployment?.commit;
  const stage = state.installed;
  if (
    !stage ||
    typeof prefix !== "string" ||
    typeof stage.revision !== "string" ||
    !/^[a-f0-9]{12}$/.test(prefix) ||
    !/^[a-f0-9]{40}$/.test(stage.revision || "") ||
    !stage.revision.startsWith(prefix) ||
    state.revision.startsWith(prefix) ||
    !stage.statuses
  )
    return null;
  const keys = Object.keys(checks);
  if (
    keys.some(
      (k) => !["pass", "fail", "skip", "missing"].includes(stage.statuses[k]),
    )
  )
    return null;
  return stage;
}
function installedPanel(state, checks) {
  const stage = installedReport(state, checks);
  if (!stage) return "";
  const keys = Object.keys(checks);
  const prefix = stage.revision.slice(0, 12);
  const left = keys.filter((k) => stage.statuses[k] !== "pass");
  const total = keys.length - left.length;
  const rows = [
    ["fail", "Ошибка или прерванный запуск"],
    ["skip", "Пропущено"],
    ["missing", "Нет отчёта"],
  ]
    .map(([value, label]) => {
      const names = left
        .filter((k) => stage.statuses[k] === value)
        .map((k) => checks[k]);
      return names.length
        ? "<div><b>" +
            label +
            " · " +
            names.length +
            "</b><ul>" +
            names.map((t) => "<li>" + esc(t) + "</li>").join("") +
            "</ul></div>"
        : "";
    })
    .join("");
  return (
    '<details class="installedChecks" data-rel="stage-' +
    prefix +
    '"><summary>На стенде пройдено <b>' +
    total +
    " / " +
    keys.length +
    "</b></summary>" +
    (rows ||
      "<p>Все технические проверки этой сборки пройдены. Независимая оценка и решение о выпуске учитываются отдельно.</p>") +
    sweepDetails(stage) +
    "<p>Результаты относятся к версии на стенде. Для другой сборки проверки выполняются заново.</p></details>"
  );
}
function checkedDeployment() {
  const b = data.github?.deployment;
  if (
    !b ||
    typeof b.commit !== "string" ||
    !/^[0-9a-f]{12}$/.test(b.commit) ||
    typeof b.version !== "string" ||
    !/^\d{1,3}\.\d{1,3}\.\d{1,3}(?:-[a-z0-9.-]{1,24})?$/.test(b.version) ||
    typeof b.at !== "string" ||
    !Number.isFinite(Date.parse(b.at))
  )
    return null;
  return b;
}
function stageSpace(build) {
  const raw = data.github?.stageSpace;
  if (
    !raw ||
    raw.commit !== build.commit ||
    !Number.isSafeInteger(raw.availableMiB) ||
    raw.availableMiB < 0 ||
    !Number.isSafeInteger(raw.requiredMiB) ||
    raw.requiredMiB <= 0 ||
    typeof raw.at !== "string" ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(raw.at)
  )
    return "";
  const time = Date.parse(raw.at);
  const elapsed = Date.now() - time;
  if (
    !Number.isFinite(time) ||
    elapsed < -60000 ||
    new Date(time).toISOString().replace(".000Z", "Z") !== raw.at
  )
    return "";
  const stale = elapsed > 60 * 60 * 1000;
  const num = (n) => n.toLocaleString("ru-RU");
  const missing = raw.requiredMiB - raw.availableMiB;
  const title =
    missing > 0
      ? "Для обновления не хватает " + num(missing) + " МиБ"
      : "На момент проверки места достаточно";
  return `<div class="stageSpace${missing > 0 ? " shortfall" : ""}"><b>${title}</b>
 <p>Свободно ${num(raw.availableMiB)} МиБ · требуется ${num(raw.requiredMiB)} МиБ</p>
 <p class="source">Замер · ${esc(date(raw.at))}${stale ? " · обновите замер перед установкой" : ""}</p>
 </div>`;
}
function deploymentStamp(revision, comparison = "") {
  const b = checkedDeployment();
  if (!b) return "";
  const mismatch = revision && !revision.startsWith(b.commit);
  return `<div class="stageBuild">
    <p>На тесте <b>${esc(b.version)}</b> · ${link("/commit/" + b.commit, b.commit)}</p>
    <p class="source">Сверка версии · ${esc(date(b.at))}</p>
    ${stageSpace(b)}
    ${mismatch ? comparison || '<p class="runError">Проверки для сборки на стенде не найдены. Выше показаны результаты ветки разработки.</p>' : ""}
  </div>`;
}
function browserOrigin(state, keys) {
  const evidence = state.browser;
  if (
    !evidence ||
    !keys.every((k) => ["pass", "fail"].includes(state.statuses[k]))
  )
    return "";
  if (evidence.mode === "browser")
    return '<p class="source browserOrigin">Playwright и Browser Use · локальная проверка на временных данных</p>';
  if (
    evidence.mode !== "ci-browser" ||
    state.statuses.github_actions !== "pass" ||
    ![evidence.run, evidence.job, evidence.attempt].every(
      (n) => Number.isSafeInteger(n) && n > 0,
    )
  )
    return "";
  return (
    '<p class="source browserOrigin">Playwright и Browser Use · ' +
    link(
      "/actions/runs/" + evidence.run + "/job/" + evidence.job,
      "GitHub Actions",
    ) +
    " · попытка " +
    evidence.attempt +
    " · временная база</p>"
  );
}

function checkCatalog() {
  const products = {
    rko: "РКО",
    savings: "Счета",
    deposit: "Депозиты",
    overnight: "Овернайт",
    tax: "Копилки",
  };
  const groups = {
    Приложение: {
      unit: "Полный прогон pytest",
      integration: "Интеграции",
      regression: "Регрессия",
      agent: "Агент",
      github_actions: "GitHub Actions",
    },
    "Критические сценарии": {
      early_effect: "Дата вступления в силу",
      news_as_rate: "Новость и официальный тариф",
      wrong_unit: "Единица измерения",
      wrong_product: "Продукт",
      wrong_region: "Регион",
      revoked_access: "Отзыв прав",
    },
    "Устойчивость и восстановление": {
      runtime_load: "Обход под нагрузкой",
      db_restore: "База, документы и индексы",
      collector_rollback: "Сборщик",
    },
  };
  const columns = {
    calculations: "Расчёт",
    playwright: "Playwright",
    browser_use: "Browser Use",
  };
  const names = [
    ...Object.keys(products).flatMap((p) =>
      Object.keys(columns).map((k) => p + "." + k),
    ),
    ...Object.values(groups).flatMap((group) => Object.keys(group)),
  ];
  const catalog = Object.assign({}, ...Object.values(groups));
  for (const [key, label] of Object.entries(products)) {
    for (const [mode, test] of Object.entries(columns)) {
      catalog[key + "." + mode] = label + " · " + test;
    }
  }
  return { products, groups, columns, names, catalog };
}
function technicalPanel() {
  const state = data.github?.technical;
  if (!state?.statuses || !/^[a-f0-9]{40}$/.test(state.revision)) return "";
  const { products, groups, columns, names, catalog } = checkCatalog();
  const passed = (keys) =>
    keys.filter((k) => state.statuses[k] === "pass").length;
  const tokens = {
    pass: ["ok", "Да", "Пройдено"],
    fail: ["fail", "Стоп", "Ошибка или проверка не завершена"],
    skip: ["fail", "Пропуск", "Пропущено"],
  };
  const mark = (k) => {
    const [kind, text, description] = Object.hasOwn(tokens, state.statuses[k])
      ? tokens[state.statuses[k]]
      : ["pending", "—", "Нет отчёта этой сборки"];
    return `<span class="grade ${kind}" title="${description}" aria-label="${description}">${text}</span>`;
  };
  const comparison = installedPanel(state, catalog);
  const version = state.revision.slice(0, 12);
  const complete = passed(names);
  return `<section class="panel technical" aria-label="Техническая приёмка">
    <div class="split"><h2>${comparison ? "Проверки ветки" : "Технические проверки"}</h2><b class="score">${complete} / ${names.length}</b></div>
    <p class="source">Сборка ${link("/commit/" + state.revision, version)} · ${esc(date(state.at))}</p>
    ${browserOrigin(
      state,
      names.filter(
        (k) => k.endsWith(".playwright") || k.endsWith(".browser_use"),
      ),
    )}
    <div class="progress" aria-hidden="true"><span style="width:${(100 * complete) / names.length}%"></span></div>
    <table><thead><tr><th scope="col">Продукт</th>${Object.values(columns)
      .map((label) => `<th scope="col">${label}</th>`)
      .join("")}</tr></thead>
      <tbody>${Object.entries(products)
        .map(
          ([k, name]) =>
            `<tr><th scope="row">${name}</th>${Object.keys(columns)
              .map((c) => `<td>${mark(k + "." + c)}</td>`)
              .join("")}</tr>`,
        )
        .join("")}</tbody>
    </table>
    ${Object.entries(groups)
      .map(
        ([title, entries], i) =>
          `<details data-rel="technical-${i}"><summary>${title}<b>${passed(Object.keys(entries))} / ${Object.keys(entries).length}</b></summary>${Object.entries(
            entries,
          )
            .map(
              ([key, value]) =>
                `<div class="line"><span>${value}</span>${mark(key)}</div>`,
            )
            .join("")}</details>`,
      )
      .join("")}
    ${sweepDetails(state) || sweepProgress(state)}
    <p class="source">Прочерк означает, что для этой сборки нет отчёта. Для выпуска нужны независимая оценка по пяти направлениям и решение владельца.</p>
    ${deploymentStamp(state.revision, comparison)}
    ${view === "overview" ? `<button class="link" data-view="quality">Покрытие и качество ${icon("arrow")}</button>` : ""}
  </section>`;
}

function monitoringPanel() {
  const m = data.github?.monitoring;
  if (!Array.isArray(m?.runs) || !m.stats || !/^\d{4}-\d{2}-\d{2}$/.test(m.day))
    return "";
  const completed = m.runs.filter((x) => x.build);
  const digest = m.digest;
  const seconds = (v) =>
    Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 2 });
  const session = (x) =>
    x.load
      ? `<span class="loadResult">Семь одновременных действий до обхода заняли ${seconds(x.load.idle)} с, во время обхода · ${seconds(x.load.active)} с. В диктовке распознано ${esc(x.load.matched)} из ${esc(x.load.total)} фрагментов.</span>`
      : "";
  const label = m.day.split("-").reverse().join(".");
  const legend = (item) =>
    item.build
      ? `<div class="runCaption"><span><strong>${esc(item.read)} из ${esc(item.total)}</strong> прочитано</span><span class="runError">Ошибок · ${esc(item.errors)}</span>${item.total > item.attempted ? `<span>Без попытки · ${esc(item.total - item.attempted)}</span>` : ""}</div>`
      : "";
  return `<section class="panel monitoring" aria-label="Плановые обходы тестового стенда">
  <div class="split"><h2>Обходы на тесте</h2><span>${esc(label)} · МСК</span></div>
  ${m.runs
    .map(
      (x) => `<div class="stageRun">
    <b>${esc(x.slot)}</b>${
      x.build
        ? `<div class="runBar">${legend(x)}
    <div class="runScale" aria-hidden="true"><i style="width:${(100 * x.read) / x.total}%"></i><i style="width:${(100 * x.errors) / x.total}%"></i></div>
    </div><span class="runLength">${esc(x.minutes)} мин ${esc(x.seconds)} с</span>`
        : `<span class="unseen">Пока нет отчёта</span>`
    }</div>`,
    )
    .join("")}
  ${completed
    .filter((r) => r.collectorOom)
    .map(
      (r) =>
        `<p class="runError memoryIncident"><b>Обход в ${esc(r.slot)}</b> · Из-за нехватки памяти остановлено процессов сборщика · ${esc(r.collectorOom)}. Проверка нагрузки не пройдена.</p>`,
    )
    .join("")}
  ${completed
    .filter((r) => r.processorRestart)
    .map(
      (r) =>
        `<p class="runError processorIncident"><b>${esc(r.processorRestart)}</b> · Обработчик перезапустился во время обхода в ${esc(r.slot)}.</p>`,
    )
    .join("")}
  <p class="runInfo">${m.changed ? "Состав реестра менялся. У каждого запуска свой список адресов. " : ""}Успешное чтение ещё не подтверждает ставку.</p>
  <div class="runStats">${[
    ["Документы", m.stats.activeDocs],
    ["Условия на дату", m.stats.onDate],
    ["Вопросы эксперту", m.stats.questions],
  ]
    .map(([k, v]) => `<div><b>${esc(v)}</b>${k}</div>`)
    .join("")}</div>
  ${m.stats.missingCitations ? `<p class="runError">Без полной ссылки на документ · ${esc(m.stats.missingCitations)}</p>` : ""}
  <details data-rel="monitoring-summary"><summary>Что удалось проверить · ${completed.length} из ${m.runs.length} обходов</summary>
   ${completed
     .map(
       (
         x,
       ) => `<div class="runMeta"><b>${esc(x.slot)} · ${esc(x.build)} · ${esc({ done: "Завершён", partial: "Частично", failed: "Прерван" }[x.status])}</b>
   <span>Проверено адресов реестра · ${esc(x.attempted)} из ${esc(x.total)}. Отложено · ${esc(x.deferred)}. Нет записи · ${esc(x.missing)}.</span>
   <span>Банков с материалами по тарифам · ${esc(x.tariffs)}, с новостями · ${esc(x.news)}. Прочитано лент · ${esc(x.feeds)}.</span>
   <span>Отложено найденных ссылок · ${esc(x.avoided)}.</span>${session(x)}</div>`,
     )
     .join("")}
   ${digest ? `<p class="runInfo digestResult">Сводка в ${esc(digest.clock)} · ${digest.partial ? "частичная" : "полная"}. Проверок в работе · ${esc(digest.outstanding)}.${digest.needsCheck != null ? ` Банков для повторной проверки · ${esc(digest.needsCheck)}.` : ""}</p>` : ""}
   <p class="runInfo">Адреса реестра заданы до запуска. Найденные на страницах ссылки учитываются отдельно. Документы и условия отражают состояние базы на момент снимка.</p>
  </details>
  <small>Снимок от ${esc(date(m.at))}</small>
  </section>`;
}

function overview() {
  const r =
    data.releases.find((x) => x.state === "active") || data.releases.at(-1);
  const ts = data.tasks.filter((t) => t.version === r.version),
    todo = ts.filter(
      (t) => ["doing", "review", "ready"].includes(t.status) && !t.blocker,
    );
  const focus =
    todo.find((t) => t.status === "doing") ||
    todo[0] ||
    ts.find((t) => t.blocker);
  const blocked = data.tasks.filter((t) => t.blocker),
    first = data.tasks.filter((t) =>
      data.releases.slice(0, 3).some((r) => r.version === t.version),
    );
  const stats = [
    ["Все задачи", done(data.tasks) + " <em>/ " + data.tasks.length + "</em>"],
    ["К первому выпуску", done(first) + " <em>/ " + first.length + "</em>"],
    ["Блокировки", blocked.length],
    ["Цель первого выпуска", "15 янв <em>2027</em>"],
  ];
  const seen = new Set();
  const recent = (data.github.runs || []).filter((v) => {
    const key = v.name + "-" + v.summary;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const checks = [...recent.slice(0, 2), ...data.checks];
  const checkRow = (c) =>
    `<div class="row check"><div class="grow"><b>${c.run ? link("/actions/runs/" + c.run, c.name) : esc(c.name)}</b><em>${esc(c.summary)} · ${esc(c.rev?.slice(0, 7))}</em></div>${pill(c.result)}</div>`;
  const focusNote = data.events.find((e) => e.id === focus?.id)?.note;
  const events = data.events.slice(0, 6);
  return `<section class="panel focus">${radar(ts)}<article><small>${esc(r.version)} · ${esc(r.title.toUpperCase())}</small><h2>${esc(focus?.title || "Приёмка версии")}</h2><p>${esc(focus?.blocker || focusNote || focus?.criteria[0] || r.scope)}</p><div class="line">${focus ? `<button class="link" data-id="${focus.id}">${focus.id} · Открыть задачу ${icon("arrow")}</button>` : ""}${data.releases.some((x) => x.test) ? stageLink : ""}</div></article></section>
 <section class="panel stats">${stats.map(([title, value], i) => `<div class="stat"><b>${value}</b><span>${title}</span>${i < 2 ? meter([data.tasks, first][i]) : ""}</div>`).join("")}</section>
 <div class="layout"><div>
 ${monitoringPanel()}
 <section class="panel"><div class="split"><h2>Текущий этап</h2><button class="link" data-view="board" data-version="${r.version}">Канбан ${icon("arrow")}</button></div>
 ${[...ts]
   .sort(
     (a, b) =>
       ["doing", "review", "ready", "todo", "done"].indexOf(a.status) -
       ["doing", "review", "ready", "todo", "done"].indexOf(b.status),
   )
   .map(item)
   .join("")}</section>
 </div><div>
 ${blocked.length ? `<section class="panel"><h2>Требуется решение</h2>${blocked.map(item).join("")}</section>` : ""}
 ${technicalPanel()}
 <section class="panel"><div class="split"><h2>Последние проверки</h2>${icon("git")}</div>
 ${checks.slice(0, 5).map(checkRow).join("")}
 ${checks.length > 5 ? `<details data-rel="past-checks"><summary>История проверок · ${checks.length - 5}</summary>${checks.slice(5).map(checkRow).join("")}</details>` : ""}</section>
 <section class="panel"><div class="split"><h2>Журнал работы</h2>${icon("clock")}</div>
 ${events.map((e) => `<button class="row" data-id="${e.id}"><span class="grow"><em>${esc(date(e.at))} · ${e.id}</em><b>${esc(e.note || labels[e.status])}</b></span></button>`).join("")}</section>
 </div></div>`;
}

function board(ts) {
  return (
    '<div class="board">' +
    Object.entries(labels)
      .map(([k, label]) => {
        const list = ts.filter((t) => t.status === k);
        return `<section class="column"><div><span class="line"><i class="dot ${k}"></i>${label}</span><code>${list.length}</code></div>
 ${
   list
     .map(
       (
         t,
       ) => `<button class="card" data-id="${t.id}"><span class="split"><code>${t.id}</code><code>${t.version}</code></span><b>${esc(t.title)}</b>
 <span class="note">${esc(data.epics[t.epic])} · ${t.priority}</span>${t.blocker ? `<span class="note fail">${esc(t.blocker)}</span>` : t.requires.some((x) => task(x).status !== "done") ? `<span class="note">После ${t.requires.filter((x) => task(x).status !== "done").join(", ")}</span>` : ""}</button>`,
     )
     .join("") || empty("Нет задач")
 }</section>`;
      })
      .join("") +
    "</div>"
  );
}
function road(ts) {
  return (
    '<div class="road">' +
    data.releases
      .map((r) => {
        const list = ts.filter((t) => t.version === r.version);
        if (!list.length) return "";
        return `<details class="panel ${r.state}" data-rel="${r.version}" ${version || epic || $("#q").value || r.state === "active" ? "open" : ""}>
 <summary class="stage"><code>${r.version}</code><div class="grow"><b>${esc(r.scope)}</b>${meter(list)}</div><span class="hint">${done(list)} из ${list.length}</span>${icon("arrow")}</summary>
 ${list.map((t) => `<div>${item(t)}${t.requires.length ? `<div class="trail"><small>ЗАВИСИТ ОТ</small>${t.requires.map(dep).join("")}</div>` : ""}</div>`).join("")}</details>`;
      })
      .join("") +
    "</div>"
  );
}
function releaseSummary(r) {
  const state = data.github?.technical;
  const stamp = checkedDeployment();
  const latest = state?.revision;
  const sha = (x) => typeof x === "string" && /^[0-9a-f]{40}$/.test(x);
  if (!sha(latest) || !state.statuses) return "";
  const { catalog, names } = checkCatalog();
  const same = stamp && latest.startsWith(stamp.commit);
  const other = stamp && !same ? installedReport(state, catalog) : null;
  const report = same ? state : other;
  const count = (run) =>
    names.filter((k) => run?.statuses?.[k] === "pass").length;
  const pending = (run) => names.filter((k) => run?.statuses?.[k] !== "pass");
  const stageRev = report?.revision;
  const known = !!report;
  const commit = (rev) => link("/commit/" + rev, rev.slice(0, 12));
  const runId = data.github?.runs?.find(
    (x) => x.rev === latest && x.name === "Radar CI",
  )?.run;
  const ci =
    Number.isSafeInteger(runId) && runId > 0
      ? link("/actions/runs/" + runId, "GitHub Actions")
      : "";
  function row(label, revision, time, res, desc) {
    const dateText =
      time && Number.isFinite(Date.parse(time)) ? esc(date(time)) : "";
    return (
      '<div class="releaseRow"><div><b>' +
      label +
      "</b><span>" +
      desc +
      "</span></div><div>" +
      (revision ? commit(revision) : "Нет сверки") +
      "<span>" +
      dateText +
      "</span></div><strong>" +
      (res ? count(res) + " / " + names.length : "Нет отчёта") +
      "</strong></div>"
    );
  }
  const blocks = known ? pending(report) : [];
  const reasons = {
    fail: "Ошибка или прерванная проверка",
    skip: "Пропущено",
    missing: "Нет отчёта",
  };
  const missed = blocks
    .map(
      (k) =>
        "<li><span>" +
        esc(catalog[k]) +
        "</span><span>" +
        esc(reasons[report.statuses[k]] || "Нет отчёта") +
        "</span></li>",
    )
    .join("");
  const coverage = state.quality?.coverage?.state;
  const quality = state.quality?.independent;
  const counts = Object.keys(directions).flatMap((p) =>
    Object.keys(indicators).map((k) => quality?.rows?.[p]?.[k]),
  );
  const readings =
    quality?.state === "measured"
      ? counts.filter((x) => Number.isFinite(x?.ratio))
      : [];
  const notice =
    quality?.state === "unsealed"
      ? "Эталонная выборка ещё не утверждена."
      : quality?.state === "invalid"
        ? "Отчёт о точности требует проверки."
        : "";
  const mismatch = stamp && !same;
  const compare = other
    ? link("/compare/" + stageRev + "..." + latest, "Сравнить код")
    : "";
  const action = !stamp
    ? "Версия теста не сверена"
    : mismatch
      ? "На тесте другая сборка"
      : "Версии кода совпадают";
  const decision = r.approval
    ? "Решение владельца · " + esc(r.approval)
    : "Для публикации нужно личное подтверждение владельца.";
  const tag =
    mismatch && !other
      ? '<p class="runError">Нет отдельного отчёта для этой сборки стенда. Результаты ветки показаны отдельно.</p>'
      : "";
  return (
    '<article class="panel releaseSummary" aria-label="Сверка сборок">' +
    '<div class="split"><h2>Проверки сборок</h2>' +
    pill(same ? "todo" : "review", action) +
    "</div>" +
    '<div class="releaseHead" aria-hidden="true"><span>Контур</span><span>Коммит и время сверки</span><span>Проверки</span></div>' +
    row("Разработка", latest, state.at, state, "Версия " + esc(r.version)) +
    row(
      "Тестовый стенд",
      stageRev || stamp?.commit,
      stamp?.at,
      report,
      esc(stamp?.version || "Нет данных"),
    ) +
    (stamp ? stageSpace(stamp) : "") +
    (report ? sweepDetails(report) : "") +
    tag +
    (missed
      ? '<details data-rel="release-' +
        stamp.commit +
        '"><summary>Что осталось проверить на стенде&nbsp;·&nbsp;' +
        blocks.length +
        "</summary><ul>" +
        missed +
        "</ul></details>"
      : "") +
    '<div class="branchFacts"><b>Приёмка ветки разработки</b><p>' +
    (coverage === "present"
      ? "Замер покрытия есть."
      : "Нет подтверждённого замера покрытия.") +
    " " +
    notice +
    " Независимых измерений · " +
    readings.length +
    " из " +
    counts.length +
    "." +
    (readings.length
      ? " Прошли порог&nbsp;·&nbsp;" +
        readings.filter((x) => x.passed === true).length +
        "."
      : "") +
    "</p><p>" +
    decision +
    "</p></div>" +
    '<div class="releaseActions"><button class="link" data-view="quality">К результатам приёмки</button>' +
    [
      stageLink,
      compare,
      Number.isSafeInteger(r.pr) && r.pr > 0
        ? link("/pull/" + r.pr, "PR #" + r.pr)
        : "",
      ci,
      link(
        "/blob/" + latest + "/docs/engineering/operations.md",
        "Выпуск и откат",
      ),
    ]
      .filter(Boolean)
      .join("") +
    "</div></article>"
  );
}
function releases(ts) {
  const active = data.releases.find(
    (r) => r.state === "active" && ts.some((t) => t.version === r.version),
  );
  const overview = active ? releaseSummary(active) : "";
  return (
    overview +
    data.releases
      .map((r) => {
        let list = ts.filter((t) => t.version === r.version);
        if (!list.length) return "";
        let tag = (data.github.tags || []).find(
          (e) => e.tag === r.version || e.tag === "v" + r.version,
        );
        let ref = (data.github.releases || []).find(
          (e) => e.tag === r.version || e.tag === "v" + r.version,
        );
        return `<section class="panel"><div class="split"><h2>${esc(r.version)} · ${esc(r.title)}</h2>${pill(r.state, r.state === "active" ? "В работе" : r.state === "planned" ? "План" : r.state === "review" ? "На проверке" : "Готово")}</div>
 ${r.state === "active" && !overview ? deploymentStamp() : ""}
 <p>${r.stage === "first" ? "Первый выпуск · цель 15 января 2027" : r.stage === "test" ? "Только тестовый контур" : "Выпуск с личным подтверждением"} · ${done(list)} из ${list.length} задач</p>${meter(list)}
 <div class="line subhead">${pill(r.test ? "review" : "todo", (r.state === "active" && checkedDeployment() ? "Запись в плане · " : "Тест · ") + (r.test || "нет сборки"))}${pill("todo", "Решение · " + (r.approval || "не запрошено"))}${pill(r.prod ? "success" : "todo", "Прод · " + (r.prod || "не выпускали"))}${r.test ? stageLink : ""}${ref ? link("/releases/tag/" + encodeURIComponent(ref.tag), "GitHub Release") : ""}${tag ? link("/commit/" + encodeURIComponent(tag.rev), "Тег " + esc(tag.tag) + " · " + esc(tag.rev.slice(0, 7))) : ""}</div>
 <details><summary class="link">Состав версии ${icon("arrow")}</summary>${list.map(item).join("")}</details></section>`;
      })
      .join("")
  );
}
function detail(id) {
  const t = task(id);
  if (!t) return;
  const dialog = $("#detail"),
    down = data.tasks.filter((x) => x.requires.includes(id)),
    gh = data.github.tasks?.[id] || {};
  selected = id;
  dialog.innerHTML = `<div class="split"><code>${t.id} · ${t.version} · ${t.priority}</code><button data-close class="close" aria-label="Закрыть">${icon("x")}</button></div>
 <h2>${esc(t.title)}</h2><div class="line">${state(t)}<span class="note">${esc(data.epics[t.epic])}</span></div><p>${esc(t.source)}</p>
 ${t.blocker ? `<div class="warning">${esc(t.blocker)}</div>` : ""}
 <h3>Действия и приёмка</h3><ol>${t.criteria.map((c) => `<li>${esc(c)}</li>`).join("")}</ol>
 ${t.evidence ? `<h3>Что проверено</h3><p>${esc(t.evidence)}</p>` : ""}
 <h3>Зависит от</h3>${t.requires.map((x) => item(task(x))).join("") || "<p>Можно начать независимо</p>"}
 <h3>Открывает работу над</h3>${down.map(item).join("") || "<p>Завершает ветку</p>"}
 <h3>Связи с GitHub</h3>
 ${pending(t) ? '<p class="note">Ожидает синхронизации с GitHub</p>' : ""}
 <div class="line">${gh.issue ? link("/issues/" + gh.issue, "Issue #" + gh.issue) : "<p>Issue пока не связан</p>"}
 ${(gh.prs || []).map((n) => link("/pull/" + n, "PR #" + n)).join(" ")}
 ${(gh.commits || []).map((s) => link("/commit/" + s, s.slice(0, 7))).join(" ")}
 ${(gh.runs || []).map((n) => link("/actions/runs/" + n, "CI #" + n)).join(" ")}</div>
 ${gh.conflict ? `<div class="warning">${esc(gh.conflict)}</div>` : ""}
 <h3>История</h3>${
   data.events
     .filter((e) => e.id === id)
     .map(
       (e) =>
         `<div class="row"><div class="grow"><em>${date(e.at)} · ${labels[e.status]}</em><p>${esc(e.note)}</p></div></div>`,
     )
     .join("") || "<p>Задача в плане</p>"
 }`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  dialog.querySelector("button").focus({ preventScroll: true });
}
let localOffline = false;
let refreshing = false;
function render() {
  let sync = data.github.asOf;
  $("#repo").innerHTML =
    `<a href="https://github.com/${esc(data.repo)}" target="_blank" rel="noopener">${icon("git")}GitHub ↗</a>${data.github.visibility === "public" ? "Публичный репозиторий · " : ""}${sync ? esc(date(sync)) : "Локальный план"}`;
  $("nav").innerHTML = Object.keys(names)
    .map(
      (k, i) =>
        `<button data-view="${k}" class="${k === view ? "active" : ""}">${icon(["grid", "map", "board", "tag", "grade"][i])}${names[k]}</button>`,
    )
    .join("");
  $("#stages").innerHTML =
    "<small>ЭТАПЫ</small>" +
    data.releases
      .map(
        (r) =>
          `<button data-version="${r.version}" class="${version === r.version || (!version && r.state === "active") ? "active" : ""}"><code>${r.version}</code>${esc(r.title)}</button>`,
      )
      .join("");
  $("h1").textContent = names[view];
  $("#searchbox").hidden = view === "quality";
  const ts = selectedRows();
  const filter = (name, title, value, items) =>
    `<select id="${name}" aria-label="${title}"><option value="">${title}</option>${items.map(([k, v]) => `<option value="${k}" ${k === value ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
  $("#filters").innerHTML =
    view === "overview" || view === "quality"
      ? ""
      : `<div class="filter">${filter(
          "version",
          "Все версии",
          version,
          data.releases.map((r) => [r.version, r.version + " · " + r.title]),
        )}${filter("epic", "Все эпики", epic, Object.entries(data.epics))}<span class="note">${ts.length} из ${data.tasks.length}</span>${epic || version || $("#q").value ? '<button class="link" data-clear>Сбросить</button>' : ""}</div>`;
  $("#page").innerHTML =
    view === "quality"
      ? quality()
      : ts.length
        ? { overview, map: road, board, releases }[view](ts)
        : empty("По этому запросу задач нет");
  const conflicts = Object.entries(data.github.tasks || {}).filter(
    ([, v]) => v.conflict,
  );
  $("#alert").innerHTML = conflicts.length
    ? "Расхождения с GitHub · " + conflicts.map(([id]) => dep(id)).join(" ")
    : "";
  if (data.github.offline)
    $("#alert").insertAdjacentHTML(
      "beforeend",
      "<div>GitHub недоступен. Локальные изменения сохранены.</div>",
    );
  stamp();
}
function stamp() {
  if (localOffline) {
    $("#stamp").textContent =
      "Связь с локальной панелью прервана. Показан последний снимок от " +
      date(data.asOf);
    return;
  }
  const sync = data.github.asOf;
  const delayed = data.tasks.filter(pending);
  $("#stamp").textContent =
    (location.protocol === "file:"
      ? "Снимок · обновите страницу после сборки"
      : "Локальная панель · автообновление") +
    " · План от " +
    date(data.asOf) +
    (sync
      ? " · Последняя сверка GitHub " + date(sync)
      : " · GitHub ещё не синхронизирован") +
    (delayed.length ? " · Ожидают сверки " + delayed.length : "");
}
function go(next, v = "") {
  view = next;
  version = v;
  epic = "";
  $("#q").value = "";
  location.hash = view;
  render();
  window.scrollTo(0, 0);
}
$("#detail").addEventListener("close", () => (selected = ""));
document.addEventListener("click", (e) => {
  const el = e.target.closest("button");
  if (!el) return;
  const d = el.dataset;
  if (d.close !== undefined) $("#detail").close();
  else if (d.id) detail(d.id);
  else if (d.view) go(d.view, d.version || "");
  else if (d.version) go("map", d.version);
  else if (d.clear !== undefined) go(view);
});
$("#q").addEventListener("input", () => {
  if (view === "overview") {
    view = "map";
    location.hash = view;
  }
  render();
});
$("#filters").addEventListener("change", (e) => {
  if (e.target.id === "version") version = e.target.value;
  else epic = e.target.value;
  render();
});
document.addEventListener("keydown", (e) => {
  if (
    e.key === "/" &&
    view !== "quality" &&
    !selected &&
    e.target.tagName !== "INPUT"
  ) {
    e.preventDefault();
    $("#q").focus();
  }
});
window.addEventListener("hashchange", () => {
  const dest = location.hash.slice(1);
  if (dest !== view) go(Object.hasOwn(names, dest) ? dest : "overview");
});
render();
if (location.protocol !== "file:")
  setInterval(async () => {
    if (document.hidden || refreshing) return;
    refreshing = true;
    try {
      const resp = await fetch("/board.json", {
        cache: "no-store",
        signal: AbortSignal.timeout(8000),
      });
      if (!resp.ok) throw Error();
      const next = await resp.json();
      if (localOffline) {
        localOffline = false;
        stamp();
      }
      if (JSON.stringify(next) !== JSON.stringify(data)) {
        const expanded = [...document.querySelectorAll("details[open]")].map(
          (x) => x.dataset.rel,
        );
        data = next;
        render();
        if (["map", "overview", "quality"].includes(view))
          document
            .querySelectorAll("details")
            .forEach((e) => (e.open = expanded.includes(e.dataset.rel)));
        if (selected) detail(selected);
      }
    } catch {
      localOffline = true;
      stamp();
    } finally {
      refreshing = false;
    }
  }, 5000);
