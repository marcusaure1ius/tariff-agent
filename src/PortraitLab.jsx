import { settingsStore } from "./ui";
import React, { useEffect, useState } from "react";
import { Input } from "@alfalab/core-components-input";
import { api, Btn, useApp, Logo, money, Select, date } from "./ui";
import {
  compare,
  cent,
  fit,
  label,
  minimum,
  titleFor,
  available,
} from "./portraitModel";

const fields = {
  monthly: "Плата за пакет, ₽",
  payments: "Платежи ЮЛ, шт.",
  own: "Переводы себе, ₽",
  person: "Другим физлицам, ₽",
  cash: "Снятие, ₽",
  rate: "Ставка другим ФЛ, %",
  subscription: "Плата за подписку, ₽",
  volume: "Лимит подписки, ₽",
};
const key = "radar.simulations.v1";
const signed = (v) => (v > 0 ? "+" : "") + money(v);
function Lab({ seed, data, mode, access, plan, baseline, draft, edit }) {
  const { bankName } = useApp();
  const [scope, setScope] = useState(seed ? "variant" : "best"),
    [result, setResult] = useState(null),
    [error, fail] = useState("");
  const [history, save] = useState(() =>
    JSON.parse(settingsStore.getItem(key) || "[]"),
  );
  const [name, rename] = useState("");
  const payload = { plan, ...draft };
  const body = JSON.stringify(payload);
  const changed = Object.keys(draft).length > 0;
  useEffect(() => {
    setResult(null);
    fail("");
    if (!changed) return;
    if (Object.values(draft).includes("")) {
      fail("Заполните изменённые поля.");
      return;
    }
    let stale = false;
    const timer = setTimeout(
      () =>
        api("profiles/simulate", JSON.parse(body))
          .then((r) => {
            if (!stale) setResult({ ...r, body });
          })
          .catch((e) => {
            if (!stale) fail(e.message);
          }),
      250,
    );
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [body, data]);
  function change(k, x) {
    const next = { ...draft, [k]: x };
    if (x === baseline[k]) delete next[k];
    edit(next);
  }
  const banks = [...new Set(data.prices.map((r) => r.bank))];
  const forPlan = (p, prices) =>
    compare(
      p,
      scope === "fixed"
        ? prices.filter((r) => r.bank !== "alfa" || r.plan === plan)
        : prices,
      scope === "variant" ? ["alfa", seed.bank] : banks,
      access,
      mode,
      scope === "variant"
        ? { alfa: seed.variant, [seed.bank]: seed.rival }
        : {},
    );
  const comparison =
    result?.body === body
      ? result
      : !changed
        ? { before: data.prices, after: data.prices }
        : null;
  const rows = comparison
    ? data.presets.map((p) => ({
        p,
        old: forPlan(p, comparison.before),
        next: forPlan(p, comparison.after),
      }))
    : [];
  const full = rows.filter((x) => x.old.rank && x.next.rank);
  const leads = (side) => full.filter((x) => x[side].gap < 0).length;
  const ties = (side) => full.filter((x) => x[side].gap === 0).length;
  const sourceRow = full.find((x) => x.p.id === seed?.id);
  const changes = full
    .map(({ p, old, next }) => ({
      p,
      v: cent(next.alfa.total - old.alfa.total),
    }))
    .filter((x) => x.v)
    .sort((a, b) => Math.abs(b.v) - Math.abs(a.v));
  const top = changes[0];
  const saved = history.filter((h) => h.plan === plan);
  return (
    <>
      <div className="pControls">
        <Select
          label="Область симуляции"
          value={scope}
          onChange={setScope}
          options={{
            ...(seed ? { variant: "Пакеты из рекомендации" } : {}),
            best: "Автоподбор по всем пакетам",
            fixed: "Только выбранный пакет",
          }}
        />
        <Select
          label="Лимит переводов и снятия"
          value={(draft.shared ?? baseline.shared) ? "shared" : "separate"}
          onChange={(v) => change("shared", v === "shared")}
          options={{
            shared: "Общий объём ФЛ и снятия",
            separate: "Раздельные объёмы",
          }}
        />
        {saved.length > 0 && (
          <Select
            label="Сохранённые гипотезы"
            value=""
            options={{
              "": "Загрузить гипотезу",
              ...Object.fromEntries(
                saved.map((r, i) => [String(i + 1), r.name]),
              ),
            }}
            onChange={(v) => {
              if (v) edit(saved[Number(v) - 1].draft);
            }}
          />
        )}
        <button className="link" onClick={() => edit({})}>
          Сбросить изменения
        </button>
      </div>
      {scope === "variant" && (
        <p className="productHint">
          Проверяем «{seed.variant}» против «{seed.rival}» (
          {bankName(seed.bank)}). В таблице выделен исходный портрет —{" "}
          {seed.title}. Для сравнения со всем рынком выберите автоподбор.
        </p>
      )}
      <div className="profileFields">
        {Object.entries(fields)
          .filter(([k]) => baseline[k] != null || k === "monthly")
          .map(([k, t]) => (
            <label key={k}>
              {t}
              <input
                aria-label={t}
                type="number"
                step={k === "rate" ? "any" : 1}
                min={0}
                value={draft[k] ?? baseline[k] ?? ""}
                placeholder="По поступлениям"
                onChange={(e) =>
                  change(k, e.target.value === "" ? "" : Number(e.target.value))
                }
              />
              {k in draft && (
                <small>
                  Было ·{" "}
                  {baseline[k]?.toLocaleString("ru-RU") ?? "по поступлениям"}
                </small>
              )}
            </label>
          ))}
      </div>
      <p className="productHint">
        Суммы операций задают бесплатные лимиты. Ставка относится к первой
        платной ступени переводов другим физлицам. При общем объёме переводы и
        снятие расходуют лимиты друг друга.{" "}
        {baseline.monthly === null
          ? "Если задать цену, она заменит зависимость от поступлений."
          : ""}
      </p>
      {error ? (
        <p role="alert">{error}</p>
      ) : !comparison ? (
        <p role="status">Пересчитываем…</p>
      ) : (
        <>
          {changed && (
            <div className="pControls">
              <Input
                size={40}
                block
                placeholder="Название гипотезы"
                value={name}
                onChange={(e) => rename(e.target.value)}
                maxLength={70}
              />
              <Btn
                disabled={!name.trim()}
                onClick={() => {
                  const list = [
                    { name: name.trim(), plan, draft },
                    ...history.filter(
                      (h) => h.plan !== plan || h.name !== name.trim(),
                    ),
                  ];
                  settingsStore.setItem(key, JSON.stringify(list));
                  save(list);
                  rename("");
                }}
              >
                Сохранить в браузере
              </Btn>
            </div>
          )}
          <div className="simNote" aria-live="polite">
            {full.length ? (
              <>
                <h3>
                  Альфа дешевле · {leads("old")} → {leads("next")} из{" "}
                  {full.length}
                </h3>
                {(ties("old") > 0 || ties("next") > 0) && (
                  <p>
                    Одинаковая цена · {ties("old")} → {ties("next")}
                  </p>
                )}
                {sourceRow && (
                  <p>
                    {seed.title} · Альфа {money(sourceRow.old.alfa.total)} →{" "}
                    <b>{money(sourceRow.next.alfa.total)}</b> ·{" "}
                    {bankName(sourceRow.next.best.bank)}{" "}
                    {money(sourceRow.next.best.total)}
                    {sourceRow.next.best.estimate ? " (предварительно)" : ""}
                  </p>
                )}
                <p>
                  {!changed
                    ? "Измените условия пакета, чтобы увидеть эффект для каждого портрета."
                    : top
                      ? "Стоимость изменилась в " +
                        changes.length +
                        " из " +
                        full.length +
                        " портретов. Наибольшее изменение — " +
                        titleFor(top.p) +
                        " (" +
                        signed(top.v) +
                        ")."
                      : "Стоимость выбранных вариантов не изменилась. Проверьте эффект на самом пакете."}
                </p>
              </>
            ) : (
              <p>Нет портретов с полным расчётом для выбранных условий.</p>
            )}
          </div>
          <div className="scroll">
            <table className="insTable simResults">
              <thead>
                <tr>
                  <th>Портрет</th>
                  <th>Альфа сейчас</th>
                  <th>После изменения</th>
                  <th>Разница</th>
                  <th>
                    {scope === "variant"
                      ? "Выбранный конкурент"
                      : "Лучший конкурент"}
                  </th>
                  <th>Место Альфы</th>
                </tr>
              </thead>
              <tbody>
                {full.map(({ p, old, next }) => {
                  const diff = cent(next.alfa.total - old.alfa.total);
                  return (
                    <tr
                      key={p.id}
                      className={seed?.id === p.id ? "origin" : undefined}
                    >
                      <td>{titleFor(p)}</td>
                      {[old, next].map(({ alfa }, i) => (
                        <td key={i}>
                          <b>{money(alfa.total)}</b>
                          <small>{label(alfa)}</small>
                        </td>
                      ))}
                      <td
                        className={diff > 0 ? "pLoss" : diff < 0 ? "pWin" : ""}
                      >
                        {signed(diff)}
                      </td>
                      <td>
                        {money(next.best.total)}
                        <small>{bankName(next.best.bank)}</small>
                      </td>
                      <td>
                        {old.rank} → {next.rank}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
export function Simulation({ data, mode: initialMode, access, seed }) {
  const [origin, clearOrigin] = useState(seed);
  const [mode, onMode] = useState(initialMode);
  const [who, setWho] = useState(access);
  const [plan, select] = useState(seed?.plan || "Быстрое развитие"),
    [draft, edit] = useState(seed?.draft || {});
  const plans = data.parameters.filter((x) =>
    data.prices.some(
      (r) => r.plan === x.plan && r.bank === "alfa" && available(r, who),
    ),
  );
  const baseline = plans.find((x) => x.plan === plan) || plans[0];
  return (
    <section className="card lab">
      <h2>Симулятор тарифов Альфы</h2>
      <p className="productHint">
        Проверка гипотезы по всем портретам. Действующие тарифы, история и
        уведомления сохраняются без изменений.
      </p>
      <div className="pControls">
        {baseline && (
          <Select
            label="Пакет для симуляции"
            options={Object.fromEntries(plans.map((r) => [r.plan, r.plan]))}
            value={baseline.plan}
            onChange={(v) => {
              clearOrigin(null);
              select(v);
              edit({});
            }}
          />
        )}
        <Select
          label="Подбор в симуляторе"
          options={{ [fit]: fit, [minimum]: "По цене" }}
          value={mode}
          onChange={onMode}
        />
        <Select
          label="Клиент в симуляторе"
          value={who}
          options={{
            "": "Все клиенты",
            new: "Новые клиенты",
            existing: "Действующие клиенты",
          }}
          onChange={(v) => {
            clearOrigin(null);
            setWho(v);
            edit({});
          }}
        />
      </div>
      {baseline ? (
        <Lab
          key={baseline.plan + who}
          seed={origin?.plan === baseline.plan ? origin : null}
          data={data}
          baseline={baseline}
          mode={mode}
          access={who}
          plan={baseline.plan}
          draft={draft}
          edit={edit}
        />
      ) : (
        <p>Нет сверенных пакетов Альфы.</p>
      )}
    </section>
  );
}

const colors = { alfa: "#e73526", tbank: "#bc8100", tochka: "#793ee6" };
export function Timeline({ data, items, current, banks, setId, mode, access }) {
  const { db, bankName } = useApp();
  const [period, choose] = useState("90");
  if (!current) return <p>Нет подходящих портретов.</p>;
  const days = { ...data.days, [db.today]: null };
  const points = Object.keys(days)
    .sort()
    .filter(
      (day) =>
        !Number(period) ||
        Date.parse(db.today) - Date.parse(day) < Number(period) * 86400000,
    )
    .map((day) => {
      const prices = days[day]
        ? Object.entries(days[day]).map(([key, [total, n, access]]) => {
            const [profile, bank, plan, addon] = key.split("|");
            return {
              profile,
              bank,
              plan,
              addon,
              total,
              paid: Array(n),
              access,
            };
          })
        : data.prices;
      return { day, ...compare(current, prices, banks, access, mode) };
    });
  const max = Math.max(
    1,
    ...points.flatMap((r) =>
      Object.values(r.offers)
        .filter(Boolean)
        .map((r) => Number(r.total)),
    ),
  );
  const x = (i) =>
    45 +
    (710 * (Date.parse(points[i].day) - Date.parse(points[0].day))) /
      Math.max(1, Date.parse(points.at(-1).day) - Date.parse(points[0].day));
  const y = (r) => 183 - (155 * Number(r.total)) / max;
  return (
    <>
      <div className="pControls">
        <Select
          label="Динамика портрета"
          options={Object.fromEntries(items.map((p) => [p.id, titleFor(p)]))}
          value={current.id}
          onChange={setId}
        />
        <Select
          label="Период динамики"
          options={{
            30: "30 дней",
            90: "90 дней",
            365: "Год",
            0: "Весь период",
          }}
          value={period}
          onChange={choose}
        />
      </div>
      {points.length > 1 && (
        <div className="simNote">
          {(() => {
            const r = points.at(-1),
              prev = points.at(-2);
            if (
              !r.rank ||
              !prev.rank ||
              Object.keys(r.offers).some(
                (k) => !!r.offers[k] !== !!prev.offers[k],
              )
            )
              return "Состав сравнения изменился или нет полного расчёта. Сверьте доступность банков в таблице.";
            const change = cent(r.gap - prev.gap);
            return (
              "С " +
              date(prev.day) +
              " место Альфы " +
              (r.rank === prev.rank
                ? "сохранилось (" + r.rank + " из " + r.count + ")"
                : "изменилось с " + prev.rank + " на " + r.rank) +
              ". " +
              (change === 0
                ? "Разница с лучшим конкурентом прежняя."
                : "Относительно лучшего конкурента Альфа стала " +
                  (change > 0 ? "дороже" : "дешевле") +
                  " на " +
                  money(Math.abs(change)) +
                  ".")
            );
          })()}
        </div>
      )}
      {points.length < 2 ? (
        <p className="simNote">
          Пока есть только один срез. График появится после следующего дня
          наблюдений.
        </p>
      ) : (
        <>
          <div className="flex">
            {banks.map((k) => (
              <span key={k} style={{ color: colors[k] }}>
                {bankName(k)}
              </span>
            ))}
          </div>
          <svg
            className="portraitChart"
            role="img"
            aria-label="Стоимость месяца по дням наблюдения"
            viewBox="0 0 820 218"
          >
            {[0, 1, 2].map((n) => (
              <g key={n}>
                <path d={"M45 " + (183 - n * 77.5) + "h710"} stroke="#e4e6ea" />
                <text x="45" y={177 - n * 77.5}>
                  {money(cent((max * n) / 2))}
                </text>
              </g>
            ))}
            {banks.map((k) => (
              <g key={k}>
                {points.map((r, i) => {
                  const quote = r.offers[k],
                    prev = points[i - 1]?.offers[k];
                  if (!quote) return null;
                  return (
                    <g key={r.day}>
                      {prev && (
                        <line
                          x1={x(i - 1)}
                          y1={y(prev)}
                          x2={x(i)}
                          y2={y(quote)}
                          stroke={colors[k]}
                          strokeWidth="2"
                        />
                      )}
                      <circle cx={x(i)} cy={y(quote)} r="3" fill={colors[k]}>
                        <title>
                          {date(r.day)} · {bankName(k)} · {money(quote.total)} ·{" "}
                          {label(quote)}
                        </title>
                      </circle>
                    </g>
                  );
                })}
              </g>
            ))}
            <text x="45" y="207">
              {date(points[0].day)}
            </text>
            <text x="755" textAnchor="end" y="207">
              {date(points.at(-1).day)}
            </text>
          </svg>
        </>
      )}
      <div className="scroll">
        <table className="insTable">
          <thead>
            <tr>
              <th>Наблюдение</th>
              {banks.map((k) => (
                <th key={k}>
                  <Logo bank={k} /> {bankName(k)}
                </th>
              ))}
              <th>Место Альфы</th>
            </tr>
          </thead>
          <tbody>
            {points
              .slice()
              .reverse()
              .map(({ day, offers, rank, count }) => (
                <tr key={day}>
                  <td>{day.split("-").reverse().join(".")}</td>
                  {banks.map((k) => (
                    <td key={k}>
                      {offers[k] ? (
                        <>
                          {money(offers[k].total)}
                          <small>{label(offers[k])}</small>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                  ))}
                  <td>{rank ? rank + " из " + count : "—"}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      <p className="productHint">
        Сегодня показан текущий расчёт, за предыдущие дни — срезы на момент
        публикации обзора. Подбор пакета повторяется для каждого дня.
      </p>
    </>
  );
}
