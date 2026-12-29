import React, { useMemo, useState } from "react";
import { Input } from "@alfalab/core-components-input";
import {
  ChevronLeft,
  ChevronRight,
  Files,
  RefreshCw,
  Search,
} from "lucide-react";
import { Btn, External, Logo, Panel, Select, useApp } from "./ui";
import { fileTarget } from "./Evidence";
import "./review.css";
import { SectionData } from "./SectionData";

const format = (v) =>
  Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 8 });
const taskWord = new Intl.PluralRules("ru");
const tabs = {
  all: "Все",
  check: "Сверить ставку",
  fill: "Дополнить",
  match: "Выбрать услугу",
};
const pageSize = 30;
const normalize = (s) =>
  s.toLowerCase().replaceAll("ё", "е").replace(/\s+/g, " ").trim();
const planName = (r) =>
  /^\d+(?:\.\d+)+\.?$/.test(r.plan?.trim()) ? "" : r.plan?.trim();
function taskFor(row, services) {
  if (row.service === "other" || !services[row.service]) return "match";
  if (
    !planName(row) ||
    (row.amount == null && !row.tiers?.length && !row.individual)
  )
    return "fill";
  return "check";
}
function rate(r) {
  if (r.individual) return "Индивидуально";
  if (r.tiers?.length) return "По диапазонам";
  if (r.amount == null) return "Нет ставки";
  return format(r.amount) + " " + (r.unit || "");
}

export function ExtractionPanel() {
  const { db, busy, submit, close } = useApp();
  const b = db.budget;
  const left = Math.max(0, b.limit - b.spent - b.reserved);
  const reason = !db.pending
    ? "В очереди нет задач."
    : db.running
      ? "Уже выполняется задание."
      : !b.enabled
        ? "Для разбора нужен ключ Polza.ai."
        : !left
          ? "Дневной лимит исчерпан."
          : "";
  return (
    <Panel title="Разбор документов">
      <p>
        Агент ищет условия в документах и сверяет их с источником. Вы увидите
        вопросы, если данные расходятся или нужно уточнить исключение.
      </p>
      <dl className="extractStats">
        <div>
          <dt>Задач в очереди</dt>
          <dd>{format(db.pending)}</dd>
        </div>
        {b.groups > 0 && (
          <div>
            <dt>Строк Excel в {format(b.groups)} группах</dt>
            <dd>{format(b.groupRows)}</dd>
          </div>
        )}
        {b.stalled > 0 && (
          <div>
            <dt>Из них отложено после ошибок</dt>
            <dd>{format(b.stalled)}</dd>
          </div>
        )}
        <div>
          <dt>Дневной лимит</dt>
          <dd>{format(b.limit)} ₽</dd>
        </div>
        <div>
          <dt>Потрачено за день</dt>
          <dd>
            {b.spent.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽
          </dd>
        </div>
        <div>
          <dt>Зарезервировано</dt>
          <dd>
            {b.reserved.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽
          </dd>
        </div>
        <div>
          <dt>Остаток лимита</dt>
          <dd>
            {left.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ₽
          </dd>
        </div>
      </dl>
      {b.groups > 0 && (
        <p>
          Агент читает соседние строки одного листа вместе. Для каждой ставки
          сохраняет ссылку на точную строку. Если ответ неполный, разделяет
          группу и проверяет её по частям.
        </p>
      )}
      <p>
        {reason ||
          "Запуск всей очереди использует платные запросы к Polza.ai в пределах дневного лимита."}
      </p>
      {!db.account || db.account.admin ? (
        <Btn
          icon={RefreshCw}
          disabled={!!reason || busy}
          loading={busy}
          onClick={async () => {
            if (await submit("run/drain", {})) close();
          }}
        >
          Запустить разбор документов
        </Btn>
      ) : null}
      <Btn onClick={close}>Вернуться к проверке</Btn>
    </Panel>
  );
}

function Fragments() {
  const { db, show, bankName, initialBank } = useApp();
  const [bank, setBank] = useState(initialBank);
  const [category, setCategory] = useState("");
  const [service, setService] = useState("");
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState("all");
  const [page, setPage] = useState(0);
  const queue = useMemo(() => {
    const buckets = { check: [], fill: [], match: [] };
    for (const doc of db.docs) {
      if (!doc.active || doc.referenceOnly || doc.duplicateOf) continue;
      for (const row of doc.rows) {
        if (row.approved || row.status === "rejected") continue;
        const task = taskFor(row, db.services);
        const title = db.services[row.service]?.[0];
        const text = normalize(
          [
            db.banks[doc.bank][0],
            doc.title,
            row.name,
            row.quote,
            row.plan,
            title,
            row.clause,
            row.loc,
            row.segment,
            rate(row),
          ].join(" "),
        );
        buckets[task].push({ doc, row, task, text });
      }
    }
    return Object.values(buckets).flat();
  }, [db]);
  const term = normalize(query);
  const counts = { all: 0, check: 0, fill: 0, match: 0 };
  const items = queue.filter(({ row, doc, task, text }) => {
    if (
      (bank && doc.bank !== bank) ||
      (category && row.category !== category) ||
      (service && row.service !== service) ||
      (term && !text.includes(term))
    )
      return false;
    counts.all++;
    counts[task]++;
    return tab === "all" || tab === task;
  });
  const last = Math.max(0, Math.ceil(items.length / pageSize) - 1);
  const current = Math.min(page, last);
  const start = current * pageSize;
  const change = (set) => (v) => {
    set(v);
    setPage(0);
  };
  const reset = () => {
    setBank("");
    setService("");
    setCategory("");
    setQuery("");
    setTab("all");
    setPage(0);
  };
  const filtered = bank || service || category || query || tab !== "all";
  const paging = items.length > 0 && (
    <div className="reviewPaging">
      <span role="status">
        {format(start + 1)}–{format(Math.min(start + pageSize, items.length))}{" "}
        из {format(items.length)}
      </span>
      {last > 0 && (
        <>
          {[-1, 1].map((step) => (
            <button
              key={step}
              disabled={current + step < 0 || current + step > last}
              aria-label={
                step === 1 ? "Следующая страница" : "Предыдущая страница"
              }
              onClick={() => {
                setPage(current + step);
                document
                  .querySelector(".reviewList")
                  ?.scrollIntoView({ block: "start" });
              }}
            >
              {step === 1 ? (
                <ChevronRight size={18} />
              ) : (
                <ChevronLeft size={18} />
              )}
            </button>
          ))}
        </>
      )}
    </div>
  );
  return (
    <section className="card reviewList">
      <div className="spread">
        <h2>Предварительные строки</h2>
        <button className="link" onClick={() => show({ type: "extraction" })}>
          <Files size={16} />
          Разбор документов · {format(db.pending)}{" "}
          {taskWord.select(db.pending) === "one"
            ? "задача"
            : taskWord.select(db.pending) === "few"
              ? "задачи"
              : "задач"}
        </button>
      </div>
      <p className="hint">
        Откройте условие, сверьте ставку со сборником банка и выберите услугу
        Альфы для сравнения.
      </p>
      <div
        className="switcher reviewTabs"
        role="group"
        aria-label="Что проверить"
      >
        {Object.entries(tabs).map(([k, title]) => (
          <button
            key={k}
            aria-pressed={tab === k}
            onClick={() => change(setTab)(k)}
          >
            {title} <span>{format(counts[k])}</span>
          </button>
        ))}
      </div>
      <label className="reviewSearchLabel" htmlFor="review-search">
        Поиск
      </label>
      <div className="reviewFilters">
        <Input
          size={40}
          block
          type="search"
          id="review-search"
          placeholder="Пакет, услуга или цитата"
          leftAddons={<Search size={17} />}
          value={query}
          onChange={(e) => change(setQuery)(e.target.value)}
        />
        <Select
          label="Банк"
          options={{
            "": "Все банки",
            ...Object.fromEntries(
              Object.entries(db.banks).map(([k, v]) => [k, v[0]]),
            ),
          }}
          value={bank}
          onChange={change(setBank)}
        />
        <Select
          label="Направление"
          options={{ "": "Все направления", ...db.categories }}
          value={category}
          onChange={change(setCategory)}
        />
        <Select
          label="Услуга в очереди"
          options={{
            "": "Все услуги",
            ...Object.fromEntries(
              Object.entries(db.services).map(([k, v]) => [k, v[0]]),
            ),
          }}
          value={service}
          onChange={change(setService)}
        />
      </div>
      <div className="reviewBar">
        {filtered ? (
          <button className="link" onClick={reset}>
            Сбросить фильтры
          </button>
        ) : (
          <span>Сначала условия с известным пакетом и ставкой</span>
        )}
        {paging}
      </div>
      {items.length > 0 && (
        <div className="reviewGrid reviewLabels" aria-hidden="true">
          <span>Банк и пакет</span>
          <span>Услуга и фрагмент сборника</span>
          <span>Ставка</span>
          <span>Что проверить</span>
        </div>
      )}
      {items.slice(start, start + pageSize).map(({ doc, row: r, task }) => {
        const title = db.services[r.service]?.[0];
        const quote = r.quote
          ?.replace(/(?:\s*\|\s*)+/g, " · ")
          .replace(/^ · | · $/g, "")
          .trim();
        return (
          <button
            className="line reviewGrid reviewItem"
            key={r.id}
            onClick={() =>
              show({ type: "map", id: doc.id, row: r, fromReview: true })
            }
          >
            <span className="reviewBank">
              <Logo bank={doc.bank} />
              <span>
                <b>{bankName(doc.bank)}</b>
                <small>{planName(r) || "Пакет не указан"}</small>
              </span>
            </span>
            <span className="reviewQuote">
              <b>
                {task === "match" ? r.name || "Услуга не определена" : title}
              </b>
              <small>{quote}</small>
            </span>
            <span className="reviewRate">{rate(r)}</span>
            <span className="reviewTask">
              {task === "match"
                ? "Выбрать услугу"
                : task === "check"
                  ? r.individual
                    ? "Условия банка"
                    : r.tiers?.length
                      ? "Диапазоны"
                      : "Сверить ставку"
                  : !planName(r)
                    ? "Уточнить пакет"
                    : "Уточнить ставку"}
              <small>{r.loc}</small>
            </span>
            <ChevronRight size={17} />
          </button>
        );
      })}
      {last > 0 && <div className="reviewBar">{paging}</div>}
      {!items.length && (
        <div className="empty" role="status">
          {queue.length
            ? "По этим фильтрам условий нет."
            : "Все найденные условия проверены."}
        </div>
      )}
    </section>
  );
}

function Question({ item }) {
  const { db, bankName, submit, show, busy } = useApp();
  const [choice, choose] = useState("");
  const [reason, explain] = useState("");
  const doc = db.docs.find((d) => d.id === item.doc);
  const row = doc?.rows.find((r) => r.id === item.row);
  const decision = item.kind === "conflict";
  const detail = decision ? item : row;
  if (!detail) return null;
  return (
    <article className="expertQuestion">
      <div className="reviewBank">
        <Logo bank={item.bank} />
        <span>
          <b>
            {bankName(item.bank)} · {detail.plan}
          </b>
          <small>
            {[
              item.members?.length > 1
                ? item.members.map((m) => m.region).join(", ")
                : detail.region,
              detail.segment,
              detail.start && "с " + detail.start,
            ]
              .filter(Boolean)
              .join(" · ")}
          </small>
        </span>
      </div>
      <div>
        <b>{db.services[detail.service]?.[0] || detail.name}</b>
        {detail.variant && detail.variant !== "Стандарт" && (
          <small>{detail.variant}</small>
        )}
        <p>{item.reason}</p>
        {decision && db.account && !db.account.admin ? (
          <p>Выбор общего тарифа доступен администратору.</p>
        ) : decision ? (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (choice && reason.trim())
                await submit("review/" + item.id + "/resolve", {
                  row: choice,
                  reason: reason.trim(),
                });
            }}
          >
            <fieldset>
              <legend>Какое условие применять?</legend>
              {item.options.map((option) => (
                <div className="rulingOption" key={option.id}>
                  <label>
                    <input
                      type="radio"
                      name={"option-" + item.id}
                      value={option.id}
                      checked={choice === option.id}
                      onChange={() => choose(option.id)}
                    />
                    <span>
                      <b>{rate(option)}</b> · {option.loc} {option.cell}
                      <span>{option.quote}</span>
                      {option.exception && <small>{option.exception}</small>}
                      {option.end && <small>По {option.end}</small>}
                    </span>
                  </label>
                  <div className="flex">
                    <External href={fileTarget(option.doc, option.loc)}>
                      Документ
                    </External>
                    {option.source?.startsWith("https://") && (
                      <External href={option.source}>На сайте банка</External>
                    )}
                  </div>
                </div>
              ))}
            </fieldset>
            <label className="reasonField">
              Основание решения
              <textarea
                value={reason}
                onChange={(e) => explain(e.target.value)}
                maxLength={2000}
                rows={2}
                required
              />
            </label>
            <Btn
              type="submit"
              loading={busy}
              disabled={busy || !choice || !reason.trim()}
              view="primary"
            >
              Применить выбранное условие
            </Btn>
          </form>
        ) : (
          <>
            <blockquote>{row.quote}</blockquote>
            {row.footnotes?.map((n) => (
              <small key={n.loc + n.quote}>
                {n.marker} {n.quote}
              </small>
            ))}
            <div className="flex">
              {item.members.map((m) => (
                <button
                  key={m.row}
                  className="link"
                  onClick={() =>
                    show({
                      type: "map",
                      id: m.doc,
                      row: db.docs
                        .find((d) => d.id === m.doc)
                        .rows.find((r) => r.id === m.row),
                      fromReview: true,
                    })
                  }
                >
                  {item.members.length > 1
                    ? "Проверить · " + m.region
                    : "Проверить условие"}
                </button>
              ))}
              <External href={fileTarget(doc.id, row.loc)}>{row.loc}</External>
              {item.count > 1 && (
                <small>Одинаковых строк · {format(item.count)}</small>
              )}
            </div>
          </>
        )}
      </div>
    </article>
  );
}

export function Review() {
  const { db, initialBank, show, bankName } = useApp();
  const [page, setPage] = useState(0);
  const [bank, filter] = useState(initialBank);
  const { questions, counts, pageSize, missing, total } = db.review;
  const list = questions.filter((q) => !bank || q.bank === bank);
  const start =
    Math.min(page, Math.max(Math.ceil(list.length / pageSize) - 1, 0)) *
    pageSize;
  const [details, setDetails] = useState(false);
  return (
    <>
      <section className="card reviewList" id="decisions">
        <div className="spread">
          <h2>Вопросы эксперту · {format(total)}</h2>
          <Select
            label="Вопросы по банку"
            value={bank}
            onChange={(v) => {
              filter(v);
              setPage(0);
            }}
            options={{
              "": "Все банки",
              ...Object.fromEntries(
                [
                  ...new Set(
                    questions
                      .map((q) => q.bank)
                      .concat(initialBank || [])
                      .filter(Boolean),
                  ),
                ].map((k) => [k, bankName(k)]),
              ),
            }}
          />
        </div>
        <p className="hint">
          Здесь собраны противоречия и исключения. До решения спорные условия
          остаются вне сравнения.
        </p>
        {list.slice(start, start + pageSize).map((q) => (
          <Question key={q.id} item={q} />
        ))}
        {!list.length && (
          <p role="status">
            {bank
              ? "По этому банку вопросов нет."
              : "Сейчас нет вопросов, которые требуют вашего решения."}
          </p>
        )}
        {list.length > pageSize && (
          <div className="reviewPaging">
            <span role="status">
              {format(start + 1)}–
              {format(Math.min(start + pageSize, list.length))} из{" "}
              {format(list.length)}
            </span>
            {[-1, 1].map((step) => (
              <button
                key={step}
                aria-label={
                  step > 0 ? "Следующие вопросы" : "Предыдущие вопросы"
                }
                disabled={step > 0 ? start + pageSize >= list.length : !start}
                onClick={() => {
                  setPage(start / pageSize + step);
                  document.getElementById("decisions")?.scrollIntoView();
                }}
              >
                {step > 0 ? (
                  <ChevronRight size={18} />
                ) : (
                  <ChevronLeft size={18} />
                )}
              </button>
            ))}
          </div>
        )}
      </section>
      <section className="card reviewList">
        <div className="spread">
          <h2>Разбор документов</h2>
          <button className="link" onClick={() => show({ type: "extraction" })}>
            <Files size={16} />
            Задания на разбор · {format(db.pending)}
          </button>
        </div>
        <p className="hint">
          В активных документах агент подтвердил {format(counts.auto)} условий,
          сотрудники — {format(counts.manual)}.
          {db.review.decisions.total > 0 && (
            <>
              {" "}
              За всё время доля ручных решений по журналу составляет{" "}
              {format(db.review.decisions.humanPercent)}% (
              {format(db.review.decisions.human)} из{" "}
              {format(db.review.decisions.total)}).
            </>
          )}
        </p>
        <dl className="reviewTotals">
          {[
            ["Нужны дополнительные данные", counts.research],
            ["Ошибки извлечения", counts.error],
            ["Повторы", counts.duplicate],
            ["Старые редакции и истёкшие условия", counts.obsolete],
          ].map(([name, n]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{format(n)}</dd>
            </div>
          ))}
        </dl>
        {counts.reference > 0 && (
          <p className="hint">
            В справочных материалах ещё {format(counts.reference)} строк. Они
            используются отдельно от сравнения тарифов.
          </p>
        )}
        {counts.error > 0 && (
          <details className="sourceContext">
            <summary>Какие строки нужно разобрать заново</summary>
            {Object.entries(db.review.errors).map(([k, n]) => (
              <div key={k} className="spread">
                <span>{k}</span>
                <b>{format(n)}</b>
              </div>
            ))}
          </details>
        )}
        {counts.research > 0 && (
          <details className="sourceContext">
            <summary>Что осталось выяснить</summary>
            <p className="hint">
              У одной строки может быть несколько пробелов.
            </p>
            {Object.entries(missing)
              .sort((a, b) => b[1] - a[1])
              .map(([k, n]) => (
                <div className="spread" key={k}>
                  <span>{k}</span>
                  <b>{format(n)}</b>
                </div>
              ))}
          </details>
        )}
        <button
          className="link"
          aria-expanded={details}
          onClick={() => setDetails(!details)}
        >
          {details
            ? "Скрыть предварительные строки"
            : "Все предварительные строки"}
        </button>
      </section>
      {details && (
        <SectionData view="records">
          <Fragments />
        </SectionData>
      )}
    </>
  );
}
