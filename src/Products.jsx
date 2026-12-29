import React, { useState } from "react";
import { Input } from "@alfalab/core-components-input";
import { Check, Megaphone, ChevronRight, Search } from "lucide-react";
import { useApp, External, Select, Logo, Panel, Empty, date } from "./ui";
import { useLoad, Sources } from "./Insights";
import { MarketBrief } from "./MarketBrief";

const cellStatus = (links) =>
  links?.some((x) => x.kind !== "news")
    ? "page"
    : links?.length
      ? "news"
      : "unknown";
const statusText = {
  page: "Страница продукта",
  news: "Только анонс",
  unknown: "Нет данных",
};
const norm = (s) =>
  s
    .toLowerCase()
    .replace(/ё/g, "е")
    .replace(/[^а-яa-z0-9]+/g, " ")
    .replace(/авто ?усн/g, "аусн")
    .trim();
const names = { alfa: "Альфа", raif: "Райффайзен", ozon: "Озон", wb: "ВБ" };
function Marker({ status }) {
  return (
    <span aria-hidden className={"productMark " + status}>
      {status === "page" ? (
        <Check size={16} strokeWidth={2.6} />
      ) : status === "news" ? (
        <Megaphone size={15} />
      ) : (
        "—"
      )}
    </span>
  );
}
const evidenceDay = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Europe/Moscow",
});
function Evidence({ links }) {
  const [more, setMore] = useState(false);
  return (
    <>
      {links.slice(0, more ? links.length : 3).map((p) => (
        <div key={p.url} className="productEvidence">
          <External href={p.url}>{p.title}</External>
          {p.summary && <p>{p.summary}</p>}
          <small>
            {p.kind === "news"
              ? "Опубликовано"
              : p.kind === "index"
                ? "Найдено в поиске"
                : "Ссылка в каталоге"}
            {p.date ? " · " + evidenceDay.format(new Date(p.date)) : ""}
            {p.segments.length ? " · " + p.segments.join(", ") : ""}
          </small>
        </div>
      ))}
      {links.length > 3 && (
        <button className="link" onClick={() => setMore(!more)}>
          {more ? "Свернуть" : "Ещё источники · " + (links.length - 3)}
        </button>
      )}
    </>
  );
}
function Rates({ bank, knowledge, segment, error }) {
  if (error) return <small>Не удалось загрузить условия из базы знаний.</small>;
  if (!knowledge) return <small>Проверяю пакеты РКО…</small>;
  const rates = knowledge.rules.filter(
    (r) =>
      r.bank === bank &&
      r.service === "monthly" &&
      (!segment || r.segment.includes(segment)) &&
      r.evidence.length,
  );
  if (!rates.length)
    return <small>Сверенных условий РКО для этого выбора пока нет.</small>;
  return (
    <details className="productRates">
      <summary>
        Обслуживание счёта · {rates.length}{" "}
        {rates.length === 1 ? "пакет" : rates.length < 5 ? "пакета" : "пакетов"}
      </summary>
      {rates.map((r) => (
        <div key={r.plan}>
          <strong>{r.plan}</strong>
          <p>{r.rule}</p>
          <Sources refs={r.evidence} />
        </div>
      ))}
    </details>
  );
}
export function ProductPanel({ id, bank, segment = "" }) {
  const { db, bankName, show } = useApp();
  const [knowledge, error] = useLoad(
    id === "account" ? "knowledge" : null,
    db.today,
  );
  const row = db.intelligence.rows.find((r) => r.key === id);
  if (!row)
    return (
      <Panel title="Продукт">
        <Empty>Обновите список продуктов.</Empty>
      </Panel>
    );
  const order = [
    ...new Set([bank, "alfa", ...Object.keys(row.cells)].filter(Boolean)),
  ];
  const comparison = bank && bank !== "alfa";
  return (
    <Panel title={row.label}>
      <p className="productHint">
        {db.categories[row.category]}
        {segment ? " · " + segment : ""} · Сопоставление по типу продукта.
        Условия подключения могут отличаться.
      </p>
      {order.map((key, i) => {
        const all = row.cells[key] || [];
        const links = segment
          ? all.filter((p) => p.segments.includes(segment))
          : all;
        if (!links.length && key !== "alfa" && bank !== key) return null;
        return (
          <div key={key} className="productDetail">
            {i === 2 && comparison && <h3>Другие банки</h3>}
            <h3>
              <Logo bank={key} />
              {bankName(key)}
            </h3>
            {links.length ? (
              <Evidence links={links} />
            ) : (
              <p className="productHint">
                {all.length
                  ? "В собранных источниках нет явного указания на этот сегмент."
                  : "В доступных источниках нет подтверждения. Наличие продукта нужно уточнить."}
              </p>
            )}
            {id === "account" && (
              <Rates
                bank={key}
                knowledge={knowledge}
                segment={segment}
                error={error}
              />
            )}
            {i === (comparison ? 1 : 0) && (
              <>
                <p className="productHint">
                  Стоимость и ограничения проверяйте по актуальным условиям
                  банка.
                </p>
                <button
                  className="link"
                  onClick={() =>
                    show({
                      type: "ask",
                      question:
                        "Сравни продукт «" +
                        row.label +
                        "» " +
                        (segment ? "для " + segment + " " : "") +
                        (comparison
                          ? "в " + bankName(bank) + " и Альфа-Банке"
                          : "у Альфа-Банка и конкурентов") +
                        ". Что известно об условиях подключения и стоимости? Приведи источники.",
                    })
                  }
                >
                  Спросить агента об условиях →
                </button>
              </>
            )}
          </div>
        );
      })}
    </Panel>
  );
}

function RawCatalog({ products }) {
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(25);
  const { bankName } = useApp();
  const found = products.filter((p) =>
    norm(bankName(p.bank) + " " + p.title).includes(norm(query)),
  );
  return (
    <details className="card rawCatalog">
      <summary>Все ссылки на страницы банков · {products.length}</summary>
      <p className="productHint">
        Включая справочные разделы и региональные страницы. Дата показывает
        последнее обнаружение ссылки.
      </p>
      <Input
        size={40}
        block
        placeholder="Поиск по банку или названию страницы"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setLimit(25);
        }}
      />
      {found.slice(0, limit).map((x) => (
        <div className="line flex" key={x.id}>
          <Logo bank={x.bank} />
          <div>
            <small>
              {bankName(x.bank)} · {date(x.seen)}
              {x.kind === "index" ? " · Найдено в поиске" : ""}
              {x.archived || x.misses ? " · Нужна проверка" : ""}
            </small>
            <External href={x.url}>{x.title}</External>
          </div>
        </div>
      ))}
      {!found.length && <Empty>Ссылок не найдено</Empty>}
      {found.length > limit && (
        <button className="link" onClick={() => setLimit(limit + 25)}>
          Показать ещё
        </button>
      )}
    </details>
  );
}

export function Products() {
  const { db, bankName, show, initialBank } = useApp();
  const [bank, setBank] = useState(initialBank);
  const [category, setCategory] = useState("");
  const [segment, setSegment] = useState("");
  const [mode, setMode] = useState("");
  const [query, setQuery] = useState("");
  const { rows, highlights } = db.intelligence;
  const filtered = !!(bank || category || segment || mode || query);
  const reset = () => {
    setBank("");
    setCategory("");
    setSegment("");
    setMode("");
    setQuery("");
  };
  const match = norm(query);
  const columns =
    bank && bank !== "alfa"
      ? [...new Set(["alfa", bank])]
      : Object.keys(db.banks);
  const events = highlights.filter((x) =>
    ["found", "launch", "feature"].includes(x.kind),
  );
  const signals = events.filter(
    (x) => (!bank || bank === x.bank) && (!category || x.category === category),
  );
  const visible = rows
    .map((row) => {
      const cells = {};
      for (const [key, links] of Object.entries(row.cells)) {
        const matches = links.filter(
          (link) => !segment || link.segments.includes(segment),
        );
        if (matches.length) cells[key] = matches;
      }
      return { ...row, cells, hasAlfa: !!row.cells.alfa };
    })
    .filter((r) => {
      if (
        (category && category !== r.category) ||
        !Object.keys(r.cells).length ||
        (bank && !r.cells[bank])
      )
        return false;
      if (
        match &&
        !norm(
          r.label +
            " " +
            db.categories[r.category] +
            " " +
            (bank ? [r.cells[bank]] : Object.values(r.cells))
              .flat()
              .map((x) => x.title)
              .join(" "),
        ).includes(match)
      )
        return false;
      if (mode === "alfa")
        return r.cells.alfa && Object.keys(r.cells).length > 1;
      if (mode === "review") return !r.hasAlfa;
      if (mode === "trend")
        return r.launches.length >= 2 && (!bank || r.launches.includes(bank));
      if (mode)
        return signals.some(
          (x) => x.family === r.key && x.kind === mode && r.cells[x.bank],
        );
      return true;
    });
  const featured = signals.filter((x) => {
    if (
      mode &&
      ["launch", "found", "feature"].includes(mode) &&
      x.kind !== mode
    )
      return false;
    if (!segment && !mode && !match) return true;
    return visible.some((r) => r.key === x.family && r.cells[x.bank]);
  });
  const modes = {
    "": "Все продукты",
    alfa: "Есть у Альфы и конкурентов",
    review: "Сверить с Альфой",
    launch: "Анонсы за 30 дней",
    found: "Впервые в каталоге",
    feature: "Обновления продуктов",
    trend: "Запуски в нескольких банках",
  };
  return (
    <>
      <MarketBrief items={featured} products filtered={filtered} />
      <section className="card productsPage">
        <div className="spread">
          <h2>
            Матрица продуктов <span role="status">{visible.length}</span>
          </h2>
          {filtered && (
            <button className="link" onClick={reset}>
              Сбросить фильтры
            </button>
          )}
        </div>
        <div className="productFilters">
          <Input
            size={40}
            block
            leftAddons={<Search size={17} />}
            placeholder="Найти продукт"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            clear
            onClear={() => setQuery("")}
          />
          <Select
            label="Банк"
            options={{
              "": "Все банки",
              ...Object.fromEntries(
                Object.keys(db.banks).map((k) => [k, bankName(k)]),
              ),
            }}
            value={bank}
            onChange={setBank}
          />
          <Select
            label="Направление"
            options={{ "": "Направление", ...db.categories }}
            value={category}
            onChange={setCategory}
          />
          <Select
            label="Сегмент"
            options={{ "": "Все сегменты", ИП: "ИП", ЮЛ: "Юрлица" }}
            value={segment}
            onChange={setSegment}
          />
          <Select
            label="Предложения"
            options={modes}
            value={mode}
            onChange={setMode}
          />
        </div>
        <div className="productLegend">
          {Object.keys(statusText).map((key) => (
            <span key={key}>
              <Marker status={key} />
              {statusText[key]}
            </span>
          ))}
          <details>
            <summary>Как читать матрицу</summary>
            <p>
              Одна строка объединяет варианты одного типа продукта. В ячейке
              можно открыть страницы банка, анонсы и сравнение с Альфой. Для
              Альфы и Сбера учитываем также официальные страницы из поиска.
              Полноту каталогов ещё проверяем.
            </p>
            {["alfa", "sber"].map((key) => {
              const scan = db.catalogScans?.[key];
              if (!scan) return null;
              const total = rows.filter(
                (r) => cellStatus(r.cells[key]) === "page",
              ).length;
              return (
                <p key={key}>
                  <strong>{bankName(key)}</strong> · типов продуктов со ссылками
                  на страницы банка — {total}. {date(scan.date, true)} ·{" "}
                  {scan.found
                    ? `автоматически собрано ссылок — ${scan.found}`
                    : "автоматически получить каталог не удалось"}
                  .
                </p>
              );
            })}
            <p>
              Прочерк означает, что подтверждения в доступных источниках нет.
              Фильтр сегмента учитывает только явные упоминания ИП и юрлиц.
              «Сверить с Альфой» показывает типы продуктов, для которых у Альфы
              нет источника ни по одному сегменту. Для анонсов в матрице
              учитываем сообщения банков за 90 дней, для запусков и новых
              находок — за 30 дней.
            </p>
          </details>
        </div>
        {mode === "review" && (
          <p className="productHint">
            Для этих продуктов в источниках Альфы пока нет совпадения. Наличие
            аналога нужно проверить.
          </p>
        )}
        {mode === "trend" && (
          <p className="productHint">
            Запуски одного типа продукта, о которых за 30 дней сообщили хотя бы
            два банка.
          </p>
        )}
        {mode === "found" && (
          <p className="productHint">
            Новые типы предложений за 30 дней после первого обхода. Дата находки
            не подтверждает запуск.
          </p>
        )}
        {visible.length ? (
          <div
            className="productScroll"
            tabIndex={0}
            role="region"
            aria-label="Сравнение продуктов по банкам"
          >
            <table className="productGrid">
              <thead>
                <tr>
                  <th scope="col">Продукт</th>
                  {columns.map((k) => (
                    <th key={k} scope="col" title={bankName(k)}>
                      <Logo bank={k} />
                      <span>{names[k] || bankName(k)}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {visible.map((row) => (
                  <tr key={row.key} data-family={row.key}>
                    <th scope="row">
                      <button
                        onClick={() =>
                          show({ type: "product", id: row.key, bank, segment })
                        }
                      >
                        <span>
                          {row.label}
                          <small>{db.categories[row.category]}</small>
                        </span>
                        <ChevronRight size={15} />
                      </button>
                    </th>
                    {columns.map((k) => {
                      const status = cellStatus(row.cells[k]);
                      return (
                        <td key={k} data-bank={k}>
                          <button
                            aria-label={[
                              row.label,
                              bankName(k),
                              statusText[status],
                            ].join(" · ")}
                            title={statusText[status]}
                            onClick={() =>
                              show({
                                type: "product",
                                id: row.key,
                                bank: k,
                                segment,
                              })
                            }
                          >
                            <Marker status={status} />
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>
            По выбранным условиям продуктов нет.
            {filtered && <button onClick={reset}>Показать все продукты</button>}
          </Empty>
        )}
      </section>
      <RawCatalog products={db.products} />
    </>
  );
}
