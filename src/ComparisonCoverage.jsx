import React, { useState } from "react";
import { ArrowRight, ChevronRight } from "lucide-react";
import { Logo, Select, date, useApp } from "./ui";

const checkLabel = {
  checked: "Проверено",
  partial: "Частично",
  failed: "Ошибка",
  empty: "Нет файлов",
  never: "Нет проверки",
  running: "Проверяем",
  queued: "В очереди",
};

function CheckStatus({ row }) {
  const { db } = useApp();
  const pending = ["queued", "running"].includes(row.update);
  const old = row.stale && !pending;
  const stamp =
    row.date &&
    !pending &&
    new Date(row.date).toLocaleString("ru-RU", {
      timeZone: "Europe/Moscow",
      ...(row.date.slice(0, 10) === db.today
        ? { hour: "2-digit", minute: "2-digit" }
        : { day: "2-digit", month: "short" }),
    });
  return (
    <small className={"checkStamp " + (old ? "stale" : row.update)}>
      {old && row.update === "checked"
        ? "Старше суток"
        : checkLabel[row.update]}
      {stamp && " · " + stamp}
    </small>
  );
}

function BankComparison({ row, filter, portraits }) {
  const { db, go, show } = useApp();
  const { bank, covered, comparable, rates, pairedRates } = row;
  const base = bank === "alfa";
  const services = db.calculationServices;
  const keys = Object.keys(services);
  const ratesMode = filter === "rates";
  const ready = base ? covered : comparable;
  const missing = keys.filter((k) => !covered.includes(k));
  const unpaired = covered.filter((k) => !base && !ready.includes(k));
  const label = (keys) => keys.map((k) => services[k]).join(", ");
  const rateNames = (keys) =>
    keys.map((k) => db.services[k]?.[0] || k).join(", ");
  const groupsMode = filter === "groups";
  const groups = (codes) => [
    ...new Set(codes.map((k) => db.serviceGroups[k]).filter(Boolean)),
  ];
  const known = groups([...covered, ...rates]);
  const matched = groups([...comparable, ...pairedRates]);
  const groupList = [...new Set(Object.values(db.serviceGroups))];
  const count = groupsMode
    ? known.length
    : ratesMode
      ? pairedRates.length
      : ready.length;
  const total = groupsMode
    ? groupList.length
    : ratesMode
      ? rates.length
      : keys.length;
  const one = filter && !ratesMode && !groupsMode;
  const profileCount = portraits?.presets.filter(({ id }) =>
    [bank, "alfa"].every((b) =>
      portraits.prices.some((r) => r.profile === id && r.bank === b),
    ),
  ).length;
  return (
    <details className="bankComparison" data-bank={bank}>
      <summary>
        <Logo bank={bank} />
        <span className="coverageName">
          <strong>{row.name}</strong>
          <CheckStatus row={row} />
          {row.revisionsToCheck.length > 0 && (
            <small className="checkStamp stale">Нужна сверка</small>
          )}
        </span>
        {one ? (
          <span
            className={
              "oneService" + (ready.includes(filter) ? " matched" : "")
            }
          >
            {ready.includes(filter)
              ? base
                ? "База"
                : "Да"
              : covered.includes(filter)
                ? "Нет пары"
                : "Нет данных"}
          </span>
        ) : (
          <span className={"coverageRatio" + (!count ? " noMatch" : "")}>
            {total ? count + " из " + total : "—"}
            <span className="serviceMeter" aria-hidden="true">
              <i style={{ width: (total ? (count / total) * 100 : 0) + "%" }} />
            </span>
          </span>
        )}
        <ChevronRight size={15} />
      </summary>
      <div className="coverageDetail">
        {row.revisionsToCheck.length > 0 && (
          <div className="revisionCheck">
            <p>
              Сборник изменился. Для расчёта по новой редакции нужно сверить
              правила.
            </p>
            {row.revisionsToCheck.map((id, i) => (
              <button
                className="link"
                key={id}
                onClick={() => show({ type: "doc", id })}
              >
                Открыть новую редакцию
                {row.revisionsToCheck.length > 1 ? " · " + (i + 1) : ""}
              </button>
            ))}
          </div>
        )}
        {groupsMode && (
          <>
            <p>
              <b>Есть проверенные условия</b>
              {known.join(", ") || "Пока нет"}
            </p>
            {!base && (
              <p>
                <b>Сопоставимы с Альфой</b>
                {matched.join(", ") || "Пока нет"}
              </p>
            )}
            {known.length < groupList.length && (
              <p>
                <b>Без проверенных условий</b>
                {groupList.filter((g) => !known.includes(g)).join(", ")}
              </p>
            )}
          </>
        )}
        {!groupsMode && ready.length > 0 && (
          <p>
            <b>{base ? "База для сравнения" : "Можно сравнить"}</b>
            {label(ready)}
          </p>
        )}
        {!groupsMode && unpaired.length > 0 && (
          <p>
            <b>Нет пары у Альфы</b>
            {label(unpaired)}
          </p>
        )}
        {!groupsMode && missing.length > 0 && (
          <p>
            <b>Нет проверенных правил</b>
            {missing.length === keys.length
              ? "Пока нет расчёта по услугам РКО."
              : label(missing)}
          </p>
        )}
        {(ratesMode || rates.length > 0) && (
          <p>
            <b>Сверенные ставки на сегодня</b>
            {rates.length ? rateNames(rates) + ". " : "Нет ставок."}
            {rates.length > 0 &&
              (pairedRates.length
                ? "Есть пара для сравнения — " + rateNames(pairedRates) + "."
                : "Нет сопоставимых ставок.")}
          </p>
        )}
        {portraits?.prices.some((r) => r.bank === bank && r.estimate) && (
          <p>Портреты со снятием наличных рассчитаны предварительно.</p>
        )}
        <div className="coverageLinks">
          {!base && profileCount > 0 && (
            <button className="link" onClick={() => go("profiles", bank)}>
              Портреты · {profileCount} из {portraits.presets.length}
            </button>
          )}
          {!base &&
            (comparable.includes("monthly") || pairedRates.length > 0) && (
              <button className="link" onClick={() => go("matrix", bank)}>
                Сравнить в матрице
              </button>
            )}
          {covered.length > 0 && (
            <button className="link" onClick={() => go("knowledge", bank)}>
              Правила расчёта
            </button>
          )}
        </div>
        <div className="checkDetails">
          {row.date && (
            <small>Последняя проверка · {date(row.date, true)} МСК</small>
          )}
          {row.stale && <small>Проверка старше суток</small>}
          {!!row.errors && <small>Ошибки при загрузке · {row.errors}</small>}
          {!!row.pending && <small>Пропущено ссылок · {row.pending}</small>}
          {row.lastSuccess && row.lastSuccess !== row.date && (
            <small>
              Последнее получение · {date(row.lastSuccess, true)} МСК
            </small>
          )}
          <button className="link" onClick={() => go("sources", bank)}>
            Источники банка <ArrowRight size={14} />
          </button>
        </div>
      </div>
    </details>
  );
}

export function ComparisonCoverage({ portraits }) {
  const { db } = useApp();
  const [filter, select] = useState("");
  const services = db.calculationServices;
  const options = {
    "": Object.keys(services).length + " услуг РКО",
    groups: "Все группы услуг",
    ...services,
    rates: "Ставки на сегодня",
  };
  const rates = filter === "rates";
  const groups = filter === "groups";
  const rivals = db.coverage.filter((r) => r.bank !== "alfa");
  const count = rivals.filter((r) =>
    groups
      ? [...r.comparable, ...r.pairedRates].some((k) => db.serviceGroups[k])
      : rates
        ? r.pairedRates.length
        : filter
          ? r.comparable.includes(filter)
          : r.comparable.length,
  ).length;
  return (
    <section className="card comparisonCoverage">
      <h2>Сравнение с Альфой</h2>
      <small>
        Конкурентов для сравнения · {count} из {rivals.length}
      </small>
      <Select
        label="Покрытие по услугам"
        options={options}
        value={filter}
        onChange={select}
      />
      <div className="coverageCaption">
        <span>Проверка, МСК</span>
        <span>
          {groups
            ? "Покрытие"
            : rates
              ? "Пар / услуг"
              : filter
                ? "Сравнение"
                : "Услуги"}
        </span>
      </div>
      {db.coverage.map((row) => (
        <BankComparison
          key={row.bank}
          filter={filter}
          row={row}
          portraits={portraits}
        />
      ))}
      <small className="coverageFoot">
        {groups
          ? "Группа учтена, если есть хотя бы одно проверенное правило или ставка. Раскройте банк, чтобы увидеть совпадения с Альфой."
          : rates
            ? "Считаем услуги с сопоставимой ставкой среди услуг со сверенными ставками на сегодня."
            : "У Альфы показаны проверенные услуги, у конкурентов — совпадения хотя бы по одному пакету. Раскройте банк для подробностей."}
      </small>
    </section>
  );
}
