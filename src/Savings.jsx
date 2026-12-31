import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  ChevronRight,
  FileText,
  Globe2,
  Search,
} from "lucide-react";
import {
  api,
  Btn,
  date,
  dayLabel,
  External,
  Logo,
  Panel,
  Select,
  useApp,
} from "./ui";
import "./savings.css";
import { ArchivedTerms, PlacementDesk, PublicTerms } from "./PlacementDesk";
import { titles } from "./placementModel";
import { blankCoverage, coverageFilters, coverageView } from "./coverage";

const labels = {
  verified: "Подтверждено",
  individual: "Индивидуально",
  private: "По запросу",
  absent: "Нет продукта",
  failed: "Ошибка",
  partial: "Частично",
  review: "На сверке",
  candidate: "Из каталога",
  waiting: "Не проверено",
  unknown: "Нет ссылки",
  stale: "Устарело",
};
const visits = {
  ok: "Адрес проверен",
  parse_error: "Ошибка разбора",
  error: "Не загружено",
  deferred: "Отложено",
  unknown: "Нет проверки",
};
const clock = (v) => (v ? date(v, true) + " МСК" : "Нет проверки");
const productNames = {
  rko: "РКО",
  savings: "Накопительный счёт",
  deposit: "Депозит",
  overnight: "Овернайт",
  tax: "Налоговая копилка",
};
const statusLabel = (r) =>
  r.status === "verified" ? r.terms + " подтв." : labels[r.status];

const year = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  year: "numeric",
});
function checked(row, asOf) {
  const at = row.checkedAt || row.catalog?.at || row.bankCheckedAt;
  if (!at) return { label: "Нет проверки", title: "Нет проверки" };
  const short =
    year.format(new Date(at)) === year.format(new Date(asOf))
      ? row.checkedAt
        ? date(at, true).replace(/,? \d{4},?/, "")
        : date(at)
      : dayLabel(at);
  const prefix = row.checkedAt
    ? ""
    : row.catalog?.at
      ? "Каталог · "
      : "Банк · ";
  return {
    label: prefix + short,
    title: (prefix || "Проверка продукта · ") + clock(at),
  };
}

function Status({ row, full = false }) {
  return (
    <span className={"savStatus " + row.status}>
      <i aria-hidden="true" />
      {full ? labels[row.status] : statusLabel(row)}
    </span>
  );
}

function Reading({ source: s, single }) {
  const requested = s.at && s.state !== "deferred";
  const saved = s.retained && s.receivedAt;
  const missing = s.state === "ok" && s.retained === false;
  const sameTime = saved && Date.parse(s.receivedAt) === Date.parse(s.at);
  const label = saved
    ? "Материал сохранён"
    : s.issue?.code === "emptyPage"
      ? "Текст не получен"
      : visits[s.state] || s.state;
  return (
    <article>
      <External href={s.url}>{s.title}</External>
      {(s.region || s.segment) && (
        <p>{[s.region, s.segment].filter(Boolean).join(" · ")}</p>
      )}
      <p>
        {label}
        {s.at ? " · " + clock(s.at) : ""}
      </p>
      {!sameTime && s.receivedAt && (
        <p className="savMeta">
          {saved ? "Время сохранения" : "Последняя копия"} ·{" "}
          {clock(s.receivedAt)}
        </p>
      )}
      {missing && (
        <p className="savMeta">
          {s.kind === "file"
            ? "Этот запрос не подтвердил редакцию файла."
            : "В этом ответе нет сохранённого текста условий."}
        </p>
      )}
      {s.deferredAt && (
        <p className="savMeta">
          Следующий запрос отложили · {clock(s.deferredAt)}
        </p>
      )}
      {s.issue ? (
        <>
          <p className="savMeta">
            {!single && <strong>{s.issue.label}. </strong>}
            {s.issue.hint}
          </p>
          {s.reason && requested && (
            <details className="savDiagnostic">
              <summary>Подробности запроса</summary>
              <p>{s.reason}</p>
            </details>
          )}
        </>
      ) : (
        s.reason && s.state !== "ok" && <p className="savMeta">{s.reason}</p>
      )}
    </article>
  );
}

export function CoveragePanel({ row, onCompare }) {
  const { go, show, close } = useApp();
  return (
    <Panel title={productNames[row.product]}>
      <div className="savPanel">
        <div className="savBank">
          <Logo bank={row.bank} />
          {row.bankName}
        </div>
        <section className="savWhy">
          <Status row={row} full />
          <p>{row.reason}</p>
          <div>Последняя проверка продукта</div>
          <strong>{clock(row.checkedAt)}</strong>
          {row.catalog?.at && (
            <p className="savMeta">
              {row.catalog.url ? (
                <External href={row.catalog.url}>Каталог банка</External>
              ) : (
                "Каталог банка"
              )}{" "}
              · {visits[row.catalog.status] || row.catalog.status} ·{" "}
              {clock(row.catalog.at)}
            </p>
          )}
          {!row.checkedAt && !row.catalog?.at && row.bankCheckedAt && (
            <p className="savMeta">
              Общая проверка банка · {clock(row.bankCheckedAt)}. Прямого запроса
              по продукту пока нет.
            </p>
          )}
          {!row.comparable && (
            <p className="savMeta">
              Для сравнения нужны подтверждённые условия на одну дату.
            </p>
          )}
        </section>
        {onCompare && row.product !== "rko" && (
          <Btn
            view="primary"
            onClick={() => {
              close();
              onCompare(row.product, row.bank);
            }}
          >
            {row.comparable ? "Рассчитать условия" : "Открыть сценарий"}
          </Btn>
        )}
        {row.terms > 0 && row.product === "rko" && (
          <button className="link" onClick={() => go("matrix", row.bank)}>
            Перейти в матрицу РКО <ArrowRight size={16} />
          </button>
        )}
        {row.archive && (
          <ArchivedTerms
            archive={{ ...row.archive, bank: row.bank, bankName: row.bankName }}
          />
        )}
        {row.notice && (
          <section>
            <h3>Справочные условия · вне расчёта</h3>
            <PublicTerms compact notice={row.notice} />
          </section>
        )}
        {row.proof.map((p, i) => (
          <blockquote key={p.id + i}>
            {p.quote}
            <div>
              <External href={p.url}>{p.title}</External> · {p.loc}
            </div>
          </blockquote>
        ))}
        {row.materials.length > 0 && (
          <section>
            <h3>Сохранённые материалы</h3>
            {row.materials.map((m) => (
              <button
                className="savDoc"
                key={m.id}
                onClick={() =>
                  show({
                    type: m.kind === "page" ? "official" : "doc",
                    id: m.id,
                  })
                }
              >
                {m.kind === "page" ? <Globe2 /> : <FileText />}
                <span>
                  {m.title}
                  <small>
                    {m.kind === "page" ? "Сайт" : "Сборник"} · {clock(m.last)}
                  </small>
                </span>
                <ChevronRight />
              </button>
            ))}
          </section>
        )}
        {row.sources.length > 0 && (
          <section>
            <h3>Проверяемые адреса</h3>
            {row.sources.map((s, i) => (
              <Reading key={i} source={s} single={row.sources.length === 1} />
            ))}
          </section>
        )}
        {row.candidates.length > 0 && (
          <section>
            <h3>Другие ссылки из каталога</h3>
            <p className="savMeta">
              Здесь могут быть похожие продукты. Эти ссылки ещё не влияют на
              расчёт.
            </p>
            {row.candidates.map((c) => (
              <article key={c.url}>
                <External href={c.url}>{c.title}</External>
                {c.at && <p>Обнаружено · {clock(c.at)}</p>}
              </article>
            ))}
          </section>
        )}
        <button className="link" onClick={() => go("sources", row.bank)}>
          Все источники банка <ArrowRight size={16} />
        </button>
      </div>
    </Panel>
  );
}

function CoverageMap({ data, onCompare, filters, change }) {
  const { show } = useApp();
  const { bank, term, product, state } = filters;
  const selectedBank =
    bank && data.items.find((r) => r.bank === bank)?.bankName;
  const products = Object.keys(productNames).filter(
    (k) => !product || product === k,
  );
  const { hit, rows, count, scope, banks, totals } = coverageView(
    data.items,
    filters,
  );
  const clear = () => change(blankCoverage);
  return (
    <section className="card coverageMap">
      <div className="savHead">
        <h2>Карта условий</h2>
        <span className="savMeta">{clock(data.asOf)}</span>
      </div>
      <p className="savLead">
        Откройте ячейку, чтобы проверить источник. Справочные условия в расчёт
        не входят.
      </p>
      <div className="savFilters">
        <label className="savSearch">
          <Search size={17} />
          <input
            type="search"
            aria-label="Поиск банка"
            placeholder="Найти банк"
            value={selectedBank || term}
            onChange={(e) =>
              change({ ...filters, term: e.target.value, bank: "" })
            }
          />
        </label>
        <Select
          label="Продукт"
          value={product}
          onChange={(product) => change({ ...filters, product })}
          options={{ "": "Все продукты", ...productNames }}
        />
        <Select
          label="Статус"
          value={state}
          onChange={(state) => change({ ...filters, state })}
          options={{
            "": "Все статусы",
            ...coverageFilters,
            ...data.states,
          }}
        />
        {(term || state || product || bank) && (
          <button className="link" onClick={clear}>
            Сбросить
          </button>
        )}
      </div>
      <div
        className="savCounts"
        role="group"
        aria-label="Итоги по выбранным условиям"
      >
        {totals.map(({ key, name, count: value }) => (
          <div key={key} data-count={key}>
            <span>{name}</span>
            <strong>
              {count ? value : "—"}
              {count > 0 && <small> из {count}</small>}
            </strong>
          </div>
        ))}
      </div>
      <div className="savScope savMeta" role="status">
        <span>
          Банков {rows.length} из {banks}
        </span>
        <span>
          {scope ? "Ячеек " + count + " из " + scope : "Нет совпадений"}
        </span>
        {state && !product && hit.size < rows.length * products.length && (
          <span>Серые ячейки вне фильтра</span>
        )}
      </div>
      <div
        className="savGrid"
        role="region"
        aria-label="Условия по банкам"
        tabIndex={0}
      >
        <table className={"savTable" + (product ? " narrow" : "")}>
          <thead>
            <tr>
              <th scope="col">
                Банки <span>{rows.length}</span>
              </th>
              {products.map((k) => (
                <th key={k} scope="col">
                  {productNames[k]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((list) => {
              const first = list.values().next().value;
              return (
                <tr key={first.bank}>
                  <th scope="row">
                    <div className="savBank">
                      <Logo bank={first.bank} />
                      {first.bankName}
                    </div>
                  </th>
                  {products.map((k) => {
                    const x = list.get(k);
                    if (!x)
                      return (
                        <td key={k} className="savMissing">
                          Нет данных
                        </td>
                      );
                    const stamp = checked(x, data.asOf);
                    const label = x.notice
                      ? "Справочные условия"
                      : x.archive
                        ? "Архив"
                        : "";
                    return (
                      <td key={k}>
                        <button
                          className={hit.has(x) ? "" : "mutedCell"}
                          aria-label={[
                            x.bankName,
                            productNames[k],
                            data.states[x.status],
                            label,
                            stamp.title,
                            hit.has(x) ? "" : "Вне фильтра",
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                          onClick={() =>
                            show({
                              type: "coverage",
                              id: x.bank + "-" + x.product,
                              row: x,
                              onCompare,
                            })
                          }
                        >
                          <Status row={x} />
                          {label && <span className="savHint">{label}</span>}
                          <small title={stamp.title}>{stamp.label}</small>
                        </button>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
        {!rows.length && (
          <p className="savBlank">
            По таким условиям банков нет.{" "}
            <button className="link" onClick={clear}>
              Очистить фильтры
            </button>
          </p>
        )}
      </div>
      <p className="savFoot">
        <BookOpen size={16} />
        Время московское. Статус «Нет ссылки» означает, что источник ещё ищем.
        Отсутствие продукта требует прямого подтверждения банка.
      </p>
    </section>
  );
}

export function Savings() {
  const { initialBank } = useApp();
  return <SavingsView key={initialBank || ""} bank={initialBank || ""} />;
}

function SavingsView({ bank }) {
  const { db } = useApp();
  const [filters, change] = useState({ ...blankCoverage, bank });
  const [tab, pick] = useState("map"),
    [filter, limit] = useState("");
  const [data, set] = useState(null),
    [error, fail] = useState(""),
    [retry, again] = useState(0);
  useEffect(() => {
    let current = true;
    api("placements")
      .then((r) => {
        if (current) {
          set(r);
          fail("");
        }
      })
      .catch((e) => {
        if (current) fail(e.message);
      });
    return () => {
      current = false;
    };
  }, [db.job?.updated, db.today, retry]);
  if (error)
    return (
      <div role="alert" className="card">
        {error} <Btn onClick={() => again((i) => i + 1)}>Повторить</Btn>
      </div>
    );
  if (!data)
    return (
      <div role="status" className="card">
        Сверяю источники и условия по банкам…
      </div>
    );
  return (
    <div className="plPage">
      <div className="plTabs" role="group" aria-label="Направление накоплений">
        {Object.entries({ map: "Карта условий", ...titles }).map(
          ([key, label]) => (
            <button
              key={key}
              data-product={key}
              aria-pressed={tab === key}
              onClick={() => {
                pick(key);
                limit("");
              }}
            >
              {label}
            </button>
          ),
        )}
      </div>
      {tab === "map" ? (
        <CoverageMap
          filters={filters}
          change={change}
          data={data}
          onCompare={(key, b) => {
            pick(key);
            limit(b);
          }}
        />
      ) : (
        <PlacementDesk
          data={data}
          key={tab + filter}
          product={tab}
          bank={filter}
        />
      )}
    </div>
  );
}
