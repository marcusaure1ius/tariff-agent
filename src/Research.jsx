import { RateText } from "./RateMovement";
import { QuoteMovement } from "./QuoteMovement";
import { PortfolioReport } from "./CostDetail";
import { useDirectory } from "./ComparisonGroups";
import { PortfolioInput } from "./PortfolioFields";
import Dictation from "./Dictation";
import { ResearchSpace, ShareReport, Report, studyLink } from "./ResearchSpace";
import {
  ChangeEvidence,
  TransitionIntro,
  isNewTransition,
} from "./ChangeNotes";
import React, { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  ClipboardList,
  FileSearch,
  Play,
  Square,
  RotateCw,
  SlidersHorizontal,
} from "lucide-react";
import { api, Btn, date, dayLabel, useApp } from "./ui";
import "./research.css";
import BookSkills from "./BookSkills";

const status = {
  queued: "В очереди",
  running: "В работе",
  done: "Готово",
  cancelled: "Остановлено",
  failed: "Нужен повтор",
};
const category = {
  portfolio: "Стоимость месяца РКО",
  page: "Открытая страница",
  mcp: "MCP · материал команды",
  relocated: "Сборник перемещён",
  discovered: "Найден файл",
  rate: "Условие РКО",
  change: "Изменение РКО",
  site: "Наблюдение на сайте",
  scheduled: "Вступит в силу",
  monitoring: "Проверка источника",
  news: "Market Watch",
  fragment: "Фрагмент",
  quote: "Расчёт",
  estimate: "Вне сравнения",
};
const products = {
  rko: "РКО",
  savings: "Накопительный счёт",
  deposit: "Депозит",
  overnight: "Овернайт",
  tax: "Налоговая копилка",
};
const samples = [
  "Сравни тарифы на снятие наличных для ИП в Москве",
  "Что изменилось у Т-Банка и Сбера?",
  "Проверь источники и новости по депозитам",
];
const labelFor = (x) =>
  x.status === "done" && x.partial ? "С пробелами" : status[x.status];
const tone = (x) => (x.status === "done" && x.partial ? "partial" : x.status);
const active = (item) => item && ["queued", "running"].includes(item.status);
const count = (n) => Number(n).toLocaleString("ru-RU");
const when = (time) => date(time * 1000, true);

export function ResearchForm({
  team = "",
  model,
  browser,
  connectors = [],
  skills = [],
  busy,
  start,
}) {
  const { db } = useApp();
  const [voice, talk] = useState(false);
  const [text, question] = useState("");
  const [skill, setSkill] = useState("");
  const [connection, setConnection] = useState("");
  const [browse, setBrowse] = useState(false);
  const [remote, choose] = useState(false);
  const [product, pick] = useState("");
  const directory = useDirectory(team);
  const [groupId, setGroup] = useState("");
  const group = directory.groups.find((g) => g.id === groupId);
  const [portfolio, changePortfolio] = useState(null);
  const [explicit, configure] = useState(false);
  const prompt = useRef();
  const key = useRef("");
  async function submit(e) {
    e.preventDefault();
    const form = e.currentTarget;
    if (busy || voice || text.trim().length < 2) return;
    const p = Object.fromEntries(new FormData(form));
    if (!key.current) key.current = crypto.randomUUID();
    const input = {
      question: text.trim(),
      banks: p.bank
        ? [p.bank]
        : skill && skills.some((s) => s.id === skill)
          ? [skills.find((s) => s.id === skill).bank]
          : [],
      product,
      query: p.query.trim(),
      steps: Number(p.steps),
      model: !!model && remote,
      browser: !!browser && browse,
      skill,
      connector: connection,
      requireConnector: !!connection && !!p.requiredMcp,
      requestId: key.current,
    };
    if (groupId && !group) return;
    if (group) {
      input.banks = group.banks;
      input.group = group.name;
    }
    if (product === "rko" && portfolio) {
      input.portfolio = portfolio;
      input.area = portfolio.terms.region;
      input.segment = portfolio.profile.startsWith("ip") ? "ИП" : "ЮЛ";
    }
    if (input.model) input.tokens = Number(p.tokens);
    if (p.amount)
      input.scenario = {
        product,
        start: p.start,
        amount: p.amount,
        currency: p.currency,
        days: product === "overnight" ? 1 : Number(p.days),
        share: product === "tax" ? p.share : null,
        eligible: p.eligible,
      };
    if (await start(input)) {
      key.current = "";
      question("");
    }
  }
  return (
    <form
      onSubmit={submit}
      onChange={() => {
        key.current = "";
      }}
      className="rsAsk"
    >
      <label htmlFor="research-question">Новое исследование</label>
      <textarea
        ref={prompt}
        id="research-question"
        value={text}
        onChange={(e) => question(e.target.value)}
        rows={2}
        required
        maxLength={2400}
        placeholder="Какие тарифы и источники нужно проверить?"
      />
      <Dictation
        value={text}
        change={(v) => {
          key.current = "";
          question(v);
        }}
        onBusy={talk}
        disabled={busy}
      />
      <div className="rsToolbar">
        <details className="rsSettings">
          <summary>
            <SlidersHorizontal size={17} /> Параметры <ChevronDown size={14} />
          </summary>
          <div className="rsFields">
            <label>
              Продукт
              <select
                aria-label="Продукт"
                value={product}
                onChange={(e) => {
                  pick(e.target.value);
                  changePortfolio(null);
                }}
              >
                <option value="">Из вопроса</option>
                {Object.entries(products).map(([k, name]) => (
                  <option key={k} value={k}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Группа сравнения
              <select
                aria-label="Группа сравнения в исследовании"
                value={groupId}
                onChange={(e) => setGroup(e.target.value)}
                disabled={browse || !!skill}
              >
                <option value="">Из вопроса или вручную</option>
                {directory.groups.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name} · {g.banks.length}
                  </option>
                ))}
              </select>
            </label>
            {directory.error && (
              <p role="alert" className="rsError">
                {directory.error}
              </p>
            )}
            <label>
              Банк
              <select
                disabled={!!group}
                aria-label="Банк"
                name="bank"
                required={browser && browse}
              >
                <option value="">Из вопроса или все</option>
                {Object.entries(db.banks).map(([k, [name]]) => (
                  <option key={k} value={k}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Лимит шагов
              <select aria-label="Лимит шагов" name="steps" defaultValue="3">
                {[1, 2, 3, 4, 5].map((n) => (
                  <option value={n} key={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Фраза в сборнике
              <input
                name="query"
                maxLength={150}
                placeholder="Например, выдача"
              />
            </label>
            {skills.length > 0 && (
              <label>
                Навык чтения
                <select
                  disabled={!!group}
                  aria-label="Навык чтения"
                  value={skill}
                  onChange={(e) => setSkill(e.target.value)}
                >
                  <option value="">Обычный поиск</option>
                  {skills.map((s) => (
                    <option key={s.id} value={s.id}>
                      {db.banks[s.bank]?.[0] || s.bank} · {s.name} v{s.edition}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {connectors.length > 0 && (
              <label>
                Источник MCP
                <select
                  aria-label="Источник MCP"
                  value={connection}
                  onChange={(e) => setConnection(e.target.value)}
                >
                  <option value="">Без подключения</option>
                  {connectors.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.teamName} · {c.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {connection && (
              <label className="rsTick">
                <input name="requiredMcp" type="checkbox" />
                Остановиться, если источник MCP недоступен
              </label>
            )}
            {browser && (
              <label className="rsTick">
                <input
                  disabled={!!group}
                  name="browser"
                  type="checkbox"
                  checked={browse}
                  onChange={(e) => setBrowse(e.target.checked)}
                />
                Найти сборник на сайте через Browser Use. Выберите один банк.
              </label>
            )}
            {product === "rko" && (
              <PortfolioInput
                portfolio={portfolio}
                set={changePortfolio}
                allowDate
              />
            )}
            {product && product !== "rko" && (
              <>
                <label className="rsTick">
                  <input
                    type="checkbox"
                    checked={explicit}
                    onChange={(e) => configure(e.target.checked)}
                  />
                  Задать сумму и срок
                </label>
                {explicit && (
                  <>
                    <label>
                      Сумма
                      <input
                        type="number"
                        min={1}
                        step="0.01"
                        name="amount"
                        required
                        defaultValue="1000000"
                      />
                    </label>
                    <label>
                      Валюта
                      <select name="currency">
                        <option>RUB</option>
                        <option>CNY</option>
                        <option>USD</option>
                        <option>EUR</option>
                      </select>
                    </label>
                    <label>
                      Начало
                      <input
                        type="date"
                        name="start"
                        required
                        defaultValue={new Date(Date.now() + 10800000)
                          .toISOString()
                          .slice(0, 10)}
                      />
                    </label>
                    {product !== "overnight" && (
                      <label>
                        Срок в днях
                        <input
                          type="number"
                          defaultValue="30"
                          min="1"
                          max="366"
                          required
                          name="days"
                        />
                      </label>
                    )}
                    {product === "tax" && (
                      <label>
                        Доля отчислений, %
                        <input
                          name="share"
                          type="number"
                          min="0.01"
                          max="100"
                          step="0.01"
                          defaultValue="6"
                          required
                        />
                      </label>
                    )}
                    <label>
                      Тип клиента
                      <select name="eligible">
                        <option value="ip">ИП</option>
                        <option value="company">ЮЛ</option>
                      </select>
                    </label>
                  </>
                )}
              </>
            )}
            {model && (
              <label>
                Лимит токенов
                <input
                  name="tokens"
                  type="number"
                  min="1"
                  max="100000"
                  required
                  defaultValue="18000"
                />
              </label>
            )}
          </div>
          <small>
            Доступны проверенные ставки РКО, изменения, сборники, накопления,
            новости и журнал источников. Для расчёта на своих условиях выберите
            продукт и задайте параметры здесь.
          </small>
        </details>
        {model ? (
          <label className="rsTick">
            <input
              type="checkbox"
              checked={remote}
              onChange={(e) => choose(e.target.checked)}
            />
            {model}
          </label>
        ) : (
          <span>Локальный поиск</span>
        )}
        <Btn
          type="submit"
          icon={Play}
          view="primary"
          loading={busy}
          disabled={busy || voice || text.trim().length < 2}
        >
          Запустить в фоне
        </Btn>
      </div>
      {model && remote && (
        <small>
          Поставщик модели получит вопрос и количество находок. Используйте
          только открытые данные.
        </small>
      )}
      {!text && (
        <div className="rsExamples">
          {samples.map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => {
                key.current = "";
                question(t);
                prompt.current.focus();
              }}
            >
              {t}
            </button>
          ))}
        </div>
      )}
    </form>
  );
}

export function SiteCompare({ item }) {
  const { show } = useApp();
  if (item.kind !== "site" || !/^[a-f0-9]{32}$/.test(item.page)) return null;
  return (
    <button
      className="link"
      type="button"
      onClick={() =>
        show({
          type: "official",
          id: item.page,
          ...(item.packagePlan ? { initialPlan: item.packagePlan } : {}),
        })
      }
    >
      {item.packagePlan ? "Открыть пакет в архиве" : "Сравнить редакции"}
    </button>
  );
}

export function isNewPublication(x) {
  return x.kind === "news" && x.newPublication === true;
}

export function PublicationMarker({ item }) {
  if (!isNewPublication(item)) return null;
  return <span className="rsDiscovery">Новое для задания</span>;
}

export function Evidence({ item: x, readOnly = false }) {
  const { db, submit, busy } = useApp();
  const [added, setAdded] = useState(false);
  const bank = db.banks[x.bank]?.[0] || "";
  return (
    <div className="rsSource">
      <div className="rsMeta">
        <PublicationMarker item={x} />
        {[
          isNewTransition(x) ? "Изменение РКО" : category[x.kind] || x.kind,
          bank !== x.title && bank,
          x.observedAt
            ? date(x.observedAt * 1000, true) + " МСК"
            : x.kind === "news" && !x.date
              ? "Дата публикации неизвестна"
              : (!isNewTransition(x) || !x.effective) &&
                x.date &&
                (x.kind === "news" ? "Опубликовано " : "") +
                  dayLabel(x.date + "T12:00:00+03:00"),
          x.kind === "site" && x.scope,
        ]
          .filter(Boolean)
          .join(" · ")}
      </div>
      <strong>{x.title}</strong>
      {(x.digest || x.filename) && (
        <p className="rsMeta">
          {x.filename || x.url.split("/").at(-1).split("?")[0]}
        </p>
      )}
      <TransitionIntro item={x} />
      <QuoteMovement item={x} />
      <p>
        <RateText item={x} />
      </p>
      {x.kind === "site" && (
        <>
          <small>Условия и дату действия проверьте в тарифном сборнике.</small>
          <div className="rsLinks">
            <SiteCompare item={x} />
          </div>
        </>
      )}
      {x.columns && (
        <small>
          Строка содержит несколько ячеек. Сверьте заголовок нужного пакета в
          оригинале.
        </small>
      )}
      {x.analysis && (
        <ChangeEvidence note={x.analysis} showAction={x.analysis.warning} />
      )}
      {x.via && (
        <div className="rsLinks">
          <a href={x.via} target="_blank" rel="noreferrer">
            Страница банка
            <ArrowUpRight size={14} />
          </a>
          {x.previous && (
            <a href={x.previous} target="_blank" rel="noreferrer">
              Прежний адрес
              <ArrowUpRight size={14} />
            </a>
          )}
          {x.digest && <small>SHA-256 · {x.digest.slice(0, 12)}</small>}
          {!readOnly && db.account?.admin && !x.known && x.digest && (
            <Btn
              view="outlined"
              disabled={busy || added}
              onClick={async () => {
                if (
                  window.confirm(
                    "Добавить найденный файл в реестр " +
                      bank +
                      "? Сборщик проверит его при следующем обновлении.",
                  )
                ) {
                  if (
                    await submit("sources", {
                      name: bank,
                      bank: x.bank,
                      url: x.url,
                      kind: "file",
                    })
                  )
                    setAdded(true);
                }
              }}
            >
              {added ? "В реестре" : "Добавить в реестр"}
            </Btn>
          )}
        </div>
      )}
      {x.warning && !x.analysis && (
        <p className="rsNote">
          Последняя проверка содержит ошибки. Сверьте актуальность по документу.
        </p>
      )}
      {x.url && (
        <a href={x.url} target="_blank" rel="noreferrer">
          {x.location || "Открыть источник"}
          <ArrowUpRight size={14} />
        </a>
      )}
    </div>
  );
}

function Scenario({ data }) {
  if (!data.scenario) return null;
  const s = data.scenario;
  return (
    <p className="rsNote">
      {data.example ? "Пример расчёта" : "Сценарий"} · {count(s.amount)}{" "}
      {s.currency} · {s.days} дн. с {s.start}
      {s.share ? " · " + s.share + "% поступлений" : ""}
    </p>
  );
}

function Timeline({ row }) {
  const { bankName } = useApp();
  return (
    <section className="rsLog">
      <h3>Ход исследования</h3>
      {row.steps.map((s, i) => {
        const data = row.outputs[i];
        if (!data) return null;
        return (
          <details key={s.tool} className="rsStep">
            <summary>
              <Check size={17} />
              <div>
                <strong>{s.name}</strong>
                <small>{s.summary}</small>
                <span className="rsMeta">
                  {when(s.at)} МСК ·{" "}
                  {s.tokens ? count(s.tokens) + " токенов" : "локально"}
                  {s.attempts > 1 ? " · попыток " + s.attempts : ""}
                </span>
              </div>
              <ChevronDown size={18} />
            </summary>
            <Scenario data={data} />
            {data.measured && (
              <p>
                Просмотрено страниц · {data.measured.pages}. Использована память
                по редакциям · {data.measured.reused}. Время чтения ·{" "}
                {data.measured.elapsedMs} мс.
              </p>
            )}
            {data.suggestion && <p className="rsNote">{data.suggestion}</p>}
            {data.attempts?.map((item, j) => (
              <div className="rsSource" key={"attempt" + j}>
                <a target="_blank" rel="noreferrer" href={item.url}>
                  {item.url}
                  <ArrowUpRight size={14} />
                </a>
                <p>{item.reason}</p>
              </div>
            ))}
            {data.items.map((x, j) => (
              <Evidence key={j} item={x} />
            ))}
            {!!data.feeMore?.length && (
              <details>
                <summary>
                  Остальные проверенные комиссии · {data.feeMore.length}
                </summary>
                {data.feeMore.map((item) => (
                  <Evidence key={item.series} item={item} />
                ))}
              </details>
            )}
            {!!data.rateMore?.length && (
              <details>
                <summary>
                  Остальные изменения действующих условий ·{" "}
                  {data.rateMore.length}
                </summary>
                {data.rateMore.map((x, j) => (
                  <Evidence item={x} key={j} />
                ))}
              </details>
            )}
            {!!data.transitionMore?.length && (
              <details>
                <summary>
                  Остальные изменения РКО · {data.transitionMore.length}
                </summary>
                {data.transitionMore.map((x, j) => (
                  <Evidence item={x} key={j} />
                ))}
              </details>
            )}
            {!!data.quoteMore?.length && (
              <details>
                <summary>
                  Остальные изменения расчёта · {data.quoteMore.length}
                </summary>
                {data.quoteMore.map((item, j) => (
                  <Evidence key={j} item={item} />
                ))}
              </details>
            )}
            {!!data.unconfirmedBanks?.length && (
              <p>
                Нет подтверждённого расчёта ·{" "}
                {data.unconfirmedBanks.map((bank) => bankName(bank)).join(", ")}
              </p>
            )}
            {!!data.missingBanks?.length && (
              <p>
                Нет сопоставимых комиссий ·{" "}
                {data.missingBanks.map(bankName).join(", ")}
              </p>
            )}
            {data.count > data.items.length &&
              !data.feeMore?.length &&
              !data.quoteMore?.length &&
              !data.rateMore?.length &&
              !data.transitionMore?.length && (
                <p>
                  Показаны первые {data.items.length} из {count(data.count)}.
                  Для более точной выборки укажите банк и продукт.
                </p>
              )}
            {!data.items.length && !data.unavailable && (
              <p>У подходящих условий пока нет источника.</p>
            )}
          </details>
        );
      })}
      {active(row) && (
        <div className="rsPending">
          <span />
          {row.operation}
        </div>
      )}
    </section>
  );
}

export function ResearchDetail({ row, change, busy, spaces = [], refresh }) {
  const report = row.report;
  return (
    <article
      className="rsFocus"
      key={row.id}
      aria-label="Результат исследования"
    >
      <header className="rsHeader">
        <div className="rsMeta" role="status">
          <span className={"rsState " + tone(row)}>{labelFor(row)}</span> ·{" "}
          {when(row.created)} МСК
        </div>
        {row.canEdit !== false && active(row) && (
          <Btn
            icon={Square}
            view="outlined"
            disabled={busy}
            onClick={() => change("cancel")}
          >
            Остановить
          </Btn>
        )}
        {row.canEdit !== false && row.status === "failed" && (
          <Btn
            icon={RotateCw}
            view="outlined"
            disabled={busy}
            onClick={() => change("resume")}
          >
            Продолжить
          </Btn>
        )}
      </header>
      {row.team && row.author && <small>Автор · {row.author}</small>}
      <h2>{row.question}</h2>
      <div className="rsProgress">
        <div style={{ width: (100 * row.done) / row.limit + "%" }} />
      </div>
      <div className="rsMetrics">
        <span>
          Шаги{" "}
          <b>
            {row.done} из {row.limit}
          </b>
        </span>
        <span>
          {row.model || "Локальный поиск"}
          {row.model && row.local ? " · перешли на локальный поиск" : ""}
        </span>
        <span>
          Токены{" "}
          <b>
            {count(row.spent)}
            {row.model ? " из " + count(row.tokens) : ""}
          </b>
        </span>
        {row.recoveries > 0 && (
          <span>
            Возобновлений <b>{row.recoveries}</b>
          </span>
        )}
      </div>
      {row.reserved > 0 && (
        <p className="rsNote">
          Включён резерв {count(row.reserved)} токенов. Точный расход для части
          запросов не получен.
        </p>
      )}
      {row.note && <p className="rsNote">{row.note}</p>}
      {["failed", "cancelled"].includes(row.status) && (
        <p className="rsNote">{row.operation}</p>
      )}
      {report && (
        <section className="rsResults">
          <h3>Что удалось установить</h3>
          <p>{report.title}</p>
          {row.outputs
            .filter((x) => x.portfolio)
            .map((o) => (
              <PortfolioReport key={o.tool} result={o.portfolio} />
            ))}

          {row.outputs
            .filter((o) => o.scenario)
            .map((o) => (
              <Scenario data={o} key={o.tool} />
            ))}
          {report.highlights.map((h) => (
            <Evidence
              key={h.step + "." + h.item}
              item={row.outputs[h.step - 1].items[h.item]}
            />
          ))}
          <p className="rsNext">
            <b>Следующий шаг</b>
            {report.action}
          </p>
        </section>
      )}
      {refresh && <ShareReport row={row} spaces={spaces} refresh={refresh} />}
      <Timeline row={row} />
    </article>
  );
}

export default function Research() {
  const query = new URLSearchParams(location.hash.split("?")[1]);
  const team = query.get("team") || "";
  const [shared, publish] = useState(query.get("share") || "");
  const [report, receive] = useState(null);
  const [search, filter] = useState("");
  const [needle, setNeedle] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setNeedle(search), 200);
    return () => clearTimeout(timer);
  }, [search]);
  function choose(key, isReport = false) {
    publish(isReport ? key : "");
    receive(null);
    select(isReport ? "" : key);
    setRow(null);
    history.replaceState(null, "", studyLink(team, key, isReport));
    refresh((r) => r + 1);
  }
  const [list, setList] = useState(null);
  const [selected, select] = useState(
    () => new URLSearchParams(location.hash.split("?")[1]).get("study") || "",
  );
  const [row, setRow] = useState(null);
  const [error, fail] = useState("");
  const [warning, alertUser] = useState("");
  const [busy, toggle] = useState(false);
  const [revision, refresh] = useState(0);
  useEffect(() => {
    let timer,
      disposed = false;
    async function update() {
      let wait = 15000;
      try {
        const params = new URLSearchParams();
        if (team) params.set("team", team);
        if (needle) params.set("q", needle);
        const latest = await api(
          "research" + (params.size ? "?" + params : ""),
        );
        if (disposed) return;
        setList(latest);
        const sharedKey =
          shared ||
          (!selected && !latest.items.length && latest.publications[0]?.id);
        const key = sharedKey ? "" : selected || latest.items[0]?.id;
        const published =
          sharedKey && /^[a-f0-9]{32}$/.test(sharedKey)
            ? await api("research/shared/" + sharedKey)
            : null;
        if (disposed) return;
        const data =
          key && /^[a-f0-9]{32}$/.test(key)
            ? await api("research/" + key)
            : null;
        if (disposed) return;
        const target = published || data;
        if (target && (target.team || "") !== team) {
          if (!team && target.team) {
            location.hash = studyLink(target.team, target.id, !!published);
            return;
          }
          throw new Error("Материал недоступен в этом пространстве.");
        }
        receive(published);
        setRow(data);
        fail("");
        if (latest.items.some(active) || active(data)) wait = 1200;
      } catch (e) {
        if (!disposed) {
          receive(null);
          setRow(null);
          if (team) setList(null);
          fail(e.message);
        }
      } finally {
        if (!disposed) timer = setTimeout(update, wait);
      }
    }
    if (!busy) update();
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [revision, selected, busy, team, shared, needle]);
  async function request(path, params) {
    if (busy) return false;
    toggle(true);
    alertUser("");
    try {
      const r = await api(path, params);
      receive(null);
      publish("");
      setRow(r);
      select(r.id);
      filter("");
      history.replaceState(null, "", studyLink(team, r.id));
      return true;
    } catch (e) {
      alertUser(e.message);
      return false;
    } finally {
      toggle(false);
    }
  }
  return (
    <div className="rsDesk">
      <ResearchSpace
        team={team}
        list={list}
        change={(t) => {
          location.hash = studyLink(t);
        }}
        refresh={() => refresh((r) => r + 1)}
      />
      {list?.canEdit && (
        <ResearchForm
          team={team}
          skills={list?.skills}
          connectors={list?.connectors}
          browser={list?.browser}
          model={list?.model}
          busy={busy}
          start={(params) =>
            request(
              "research" + (team ? "?team=" + encodeURIComponent(team) : ""),
              params,
            )
          }
        />
      )}
      {warning && (
        <p role="alert" className="rsError">
          {warning}
        </p>
      )}
      {error && (
        <div role="alert" className="rsError">
          {error}
          <a href={studyLink("")}>К личным исследованиям</a>
          <button onClick={() => refresh((r) => r + 1)}>Обновить</button>
        </div>
      )}
      {list && (
        <BookSkills
          key={list.spaces.map((t) => t.id + t.role).join("|")}
          team={team}
          onChange={() => refresh((r) => r + 1)}
        />
      )}
      <div className="rsGrid">
        <aside className="rsList">
          <h2>
            <ClipboardList size={19} />
            {team ? "Исследования команды" : "Мои исследования"}
          </h2>
          <input
            type="search"
            className="spaceSearch"
            aria-label="Поиск в исследованиях"
            placeholder="Поиск в этом пространстве"
            maxLength={150}
            value={search}
            onChange={(e) => {
              filter(e.target.value);
              choose("");
            }}
          />
          {!!list?.publications.length && (
            <>
              <h3 className="spaceHeading">От коллег</h3>
              <div>
                {list.publications.map((p) => (
                  <button
                    key={p.id}
                    className="sharedResult"
                    disabled={busy}
                    onClick={() => choose(p.id, true)}
                    aria-current={report?.id === p.id ? "true" : undefined}
                  >
                    <b>{p.title}</b>
                    <small>{p.author}</small>
                    <span className="rsMeta">{when(p.created)}</span>
                  </button>
                ))}
              </div>
              {!!list.items.length && <h3 className="spaceHeading">Запуски</h3>}
            </>
          )}
          <div>
            {list?.items.map((x) => (
              <button
                key={x.id}
                aria-current={row?.id === x.id ? "true" : undefined}
                onClick={() => choose(x.id)}
                disabled={busy}
              >
                <b>{x.question}</b>
                <small className={"rsState " + tone(x)}>
                  {labelFor(x)} · {x.done} из {x.limit}
                </small>
                <span className="rsMeta">{when(x.created)}</span>
              </button>
            ))}
          </div>
          {!list?.items.length && !list?.publications.length && (
            <p>
              {needle
                ? "Совпадений нет."
                : list
                  ? "Здесь будут последние 50 исследований."
                  : error
                    ? "Нет доступа."
                    : "Загружаем…"}
            </p>
          )}
        </aside>
        {report ? (
          <Report
            report={report}
            Evidence={Evidence}
            refresh={() => choose("")}
          />
        ) : row ? (
          <ResearchDetail
            spaces={list?.spaces}
            refresh={() => refresh((r) => r + 1)}
            row={row}
            busy={busy}
            change={(action) => request("research/" + action, { id: row.id })}
          />
        ) : (
          <div className="rsBlank">
            <FileSearch size={34} />
            <h2>
              {error
                ? "Откройте доступное исследование"
                : needle
                  ? "Поиск по материалам"
                  : list?.canEdit === false
                    ? "Пока нет результатов"
                    : list?.items.length
                      ? "Открываем исследование…"
                      : "Начните с вопроса о рынке"}
            </h2>
            <p>
              Агент сохранит ход работы и ссылки на документы. Вкладку можно
              закрыть и вернуться к результату позже.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
