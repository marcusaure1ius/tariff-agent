import { settingsStore } from "./ui";
import { bandSummary } from "./FeeBands";
import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  Bell,
  ChevronRight,
  SlidersHorizontal,
} from "lucide-react";
import {
  api,
  Btn,
  useApp,
  Logo,
  money,
  dayLabel,
  Select,
  External,
} from "./ui";
import "./insights.css";
import { PaymentOption } from "./PaymentOption";
import { Advice, useAdvice } from "./PortraitAdvice";

import {
  minimum,
  fit,
  label,
  pick as selectPrice,
  pricingVersion,
  available,
  comparable,
  cause,
} from "./portraitModel";
const format = (n) =>
  Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 2 });
const signed = (n) => (n > 0 ? "+" : "") + money(n);
const delta = (a, b) =>
  comparable(a) && comparable(b)
    ? Math.round((Number(b.total) - Number(a.total)) * 100) / 100
    : null;
export const preferenceKey = "radar.portraits.v1";
const arrayOptions = (values) => Object.fromEntries(values.map((v) => [v, v]));
const bankOptions = (db) =>
  Object.fromEntries(Object.entries(db.banks).map(([k, v]) => [k, v[0]]));
export function useLoad(path, version) {
  const [value, set] = useState(null),
    [loaded, mark] = useState(null),
    [error, fail] = useState("");
  useEffect(() => {
    if (!path) return;
    let stale = false;
    api(path)
      .then((v) => {
        if (!stale) {
          set(v);
          if (path === "profiles") mark(version);
          fail("");
        }
      })
      .catch((e) => {
        if (!stale) {
          if (path === "profiles") {
            set(null);
            mark(version);
          }
          fail(e.message);
        }
      });
    return () => {
      stale = true;
    };
  }, [path, version]);
  if (path === "profiles" && loaded !== version) return [null, ""];
  return [value, error];
}
export function Sources({ refs }) {
  return (
    <div className="proof">
      {refs.map((e) => (
        <External key={e.url} href={e.url}>
          {e.title} · {e.loc} · {e.date}
        </External>
      ))}
    </div>
  );
}
function Diff({ base, rival }) {
  const value = delta(base, rival);
  if (value === null) return <>—</>;
  return (
    <span className={value < 0 ? "cheaper" : value > 0 ? "costlier" : ""}>
      {signed(value)}
      {Number(base.total) > 0 && (
        <small>
          {value > 0 ? "+" : ""}
          {format((100 * value) / Number(base.total))}%
        </small>
      )}
    </span>
  );
}

function TransferBoundary({ item }) {
  if (!item) return null;
  const title = item.service === "own" ? "себе" : "другому физлицу";
  const rate = format(Number(item.rate)) + "%";
  return (
    <section
      className="paymentOption"
      aria-label="Комиссия при пересечении лимита"
    >
      <strong>
        Перевод {title} · {money(item.amount)}
      </strong>
      <div>
        {item.count > 1 && (
          <>
            Операция {item.number} из {item.count}.{" "}
          </>
        )}
        Из общего лимита {money(item.limit)} осталось {money(item.remaining)}.
      </div>
      <dl>
        <dt>
          С превышения · {rate} от {money(item.excess)}
        </dt>
        <dd>{money(item.excessFee)}</dd>
        <dt>
          Со всей операции · {rate} от {money(item.amount)}
        </dt>
        <dd>{money(item.entireFee)}</dd>
      </dl>
      <span>
        В таблице показана комиссия с превышения. Нужно уточнить у банка, с
        какой суммы он берёт комиссию при переходе через лимит.
      </span>
    </section>
  );
}

function PriceCell({ quote, field, values }) {
  if (!quote) return <td>—</td>;
  const v = values[field === "transfers" ? "payments" : field];
  const limit = quote.limits?.[field];
  const amount = (n) => (field === "transfers" ? format(n) + " шт." : money(n));
  return (
    <td>
      {money(quote.costs[field])}
      {v > 0 && limit !== undefined && (
        <small>
          {limit === 0 ? (
            "Без бесплатного лимита"
          ) : (
            <>
              Без комиссии · {limit === null ? "без лимита" : amount(limit)}
              {limit !== null && v > limit && <> · сверх {amount(v - limit)}</>}
            </>
          )}
        </small>
      )}
    </td>
  );
}
export function Details({
  data,
  simulate,
  selected,
  base,
  rival,
  onBase,
  onRival,
  bank,
  access,
  save,
}) {
  const { bankName } = useApp();
  const [values, set] = useState(selected.profile),
    [rows, update] = useState([]),
    [error, fail] = useState("");
  const changed = JSON.stringify(values) !== JSON.stringify(selected.profile);
  useEffect(() => {
    let stale = false;
    update([]);
    save(null);
    fail("");
    const timer = setTimeout(() => {
      if (Object.values(values).includes("")) {
        fail("Заполните все поля, укажите 0 при отсутствии операции.");
        return;
      }
      api("profiles/calculate", values)
        .then((r) => {
          if (!stale) {
            update(r);
            if (!r.length) fail("Для расчёта не хватает сверенных редакций.");
          }
        })
        .catch(() => {
          if (!stale)
            fail(
              "Проверьте объёмы и число переводов. Один раз можно снять до 300 000 ₽. Нужен активный месяц.",
            );
        });
    }, 180);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [values, data]);
  const input = (key, title, max = 1e9) => (
    <label>
      {title}
      <input
        type="number"
        step={1}
        min={key.endsWith("count") ? 1 : 0}
        max={max}
        value={values[key]}
        onChange={(e) =>
          set({
            ...values,
            [key]: e.target.value === "" ? "" : Number(e.target.value),
          })
        }
      />
    </label>
  );
  const pick = (b, name) => selectPrice(rows, b, name, access);
  const a = pick("alfa", base),
    b = pick(bank, rival);
  const canCompare = comparable(a) && comparable(b);
  const recommendation = useAdvice(
    canCompare
      ? {
          profile: values,
          access,
          bank,
          fixed: { alfa: label(a), [bank]: label(b) },
        }
      : null,
    data,
  );
  const history = data.history.filter(
    (h) =>
      h.profile === selected.id &&
      ((h.bank === "alfa" && a && label(h) === label(a)) ||
        (h.bank === bank && b && label(h) === label(b))),
  );
  return (
    <section className="card portraitDetails">
      <div className="spread">
        <h2>
          {values.segment} · {format(values.income)} ₽ ·{" "}
          {changed
            ? "свой сценарий"
            : selected.name ||
              (selected.share === 80 ? "основной сценарий" : "редкий сценарий")}
        </h2>
        <button className="link" onClick={() => set(selected.profile)}>
          Сбросить параметры
        </button>
      </div>
      <div className="profileFields">
        {input("income", "Поступления, ₽", 1e10)}
        {input("payments", "Платежи ЮЛ, шт.", 1e6)}
        {values.segment === "ИП" && input("own", "ИП себе, ₽")}
        {values.segment === "ИП" && input("own_count", "Себе, переводов", 1000)}
        {input("person", "Другим ФЛ, ₽")}
        {input("person_count", "Другим ФЛ, переводов", 1000)}
        {input("cash", "Снять по карте, ₽", 300000)}
      </div>
      <div className="filters flex">
        <Select
          label="Порядок операций"
          value={values.cash_first ? "first" : "last"}
          options={{
            last: "Сначала другим ФЛ, затем снятие",
            first: "Сначала снятие, затем другим ФЛ",
          }}
          onChange={(v) => set({ ...values, cash_first: v === "first" })}
        />
        <Btn disabled={!!error || !rows.length} onClick={() => save(values)}>
          Сохранить как новый портрет
        </Btn>
        {changed && (
          <span className="profileDraft">
            Свой сценарий. Радар продолжает следить за исходным портретом.
          </span>
        )}
      </div>
      <details className="method">
        <summary>Условия расчёта</summary>
        <p>
          Полный активный месяц в Москве. Оборот принят за обычные безналичные
          поступления. Сначала ИП переводит себе в тот же банк. Другим физлицам
          — по реквизитам в другой банк. Переводы каждого типа равными частями,
          снятие в своём банкомате за один раз или по дням в пределах лимита
          карты. Без промо, предоплаты и трат по карте. Для ВТБ учитываем
          ежемесячную плату за одну физическую карту в сумме снятия.
        </p>
      </details>
      {error ? (
        <p role="alert">{error}</p>
      ) : !rows.length ? (
        <p>Рассчитываем…</p>
      ) : (
        <>
          {b?.estimate && (
            <>
              <p className="productHint">
                {b.cashNotice && "Снятие рассчитано по уведомлению банка. "}
                {b.transferBoundary && "Один перевод пересекает общий лимит. "}
                До проверки комиссии сравнение цен и рекомендации недоступны.
              </p>
              <TransferBoundary item={b.transferBoundary} />
            </>
          )}
          {canCompare && (
            <>
              <p className="portraitReason">{cause(a, b, data.labels)}</p>
              <Advice
                insight={recommendation.rows?.custom}
                error={recommendation.error}
                alfa={a}
                best={b}
                labels={data.labels}
                simulate={!changed && ((h) => simulate(selected, a, b, h))}
              />
              {changed && recommendation.rows?.custom?.proposal && (
                <p className="productHint">
                  Сохраните портрет, чтобы проверить гипотезу в симуляторе по
                  всем портретам.
                </p>
              )}
            </>
          )}
          <div className="scroll">
            <table
              className="insTable breakdown"
              aria-label="Состав расходов за месяц"
              role="table"
            >
              <thead>
                <tr>
                  <th scope="col">Состав расходов</th>
                  <th scope="col">
                    Альфа-Банк<small>{a ? label(a) : "—"}</small>
                  </th>
                  <th scope="col">
                    {bank ? bankName(bank) : "Конкурент"}
                    <small>
                      {b ? label(b) : "—"}
                      {b?.estimate && " · предварительно"}
                    </small>
                  </th>
                  <th scope="col">Разница</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.labels)
                  .filter(([k]) => k !== "own" || values.segment === "ИП")
                  .map(([k, v]) => (
                    <tr key={k}>
                      <td role="rowheader">{v}</td>
                      {[a, b].map((quote, i) => (
                        <PriceCell
                          key={i}
                          field={k}
                          quote={quote}
                          values={values}
                        />
                      ))}
                      <td>
                        {canCompare
                          ? signed(
                              Math.round((b.costs[k] - a.costs[k]) * 100) / 100,
                            )
                          : "—"}
                      </td>
                    </tr>
                  ))}
                {values.segment === "ИП" && (
                  <tr className="subtotal">
                    <td role="rowheader">Все переводы физлицам</td>
                    {[a, b].map((r, i) => (
                      <td key={i}>
                        {r
                          ? money(Number(r.costs.own) + Number(r.costs.person))
                          : "—"}
                      </td>
                    ))}
                    <td>
                      {canCompare
                        ? signed(
                            Math.round(
                              (Number(b.costs.own) +
                                Number(b.costs.person) -
                                a.costs.own -
                                a.costs.person) *
                                100,
                            ) / 100,
                          )
                        : "—"}
                    </td>
                  </tr>
                )}
              </tbody>
              <tfoot>
                <tr>
                  <td role="rowheader">Итого за месяц</td>
                  <td>{a ? money(a.total) : "—"}</td>
                  <td>{b ? money(b.total) : "—"}</td>
                  <td>
                    <Diff base={a} rival={b} />
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
          {!changed &&
            selected.id === "ip0" &&
            a &&
            label(a) === "Ноль за обслуживание" && (
              <details className="reconcile">
                <summary>Разница с расчётом за 7 ноября</summary>
                <p>
                  В ноябрьском анализе — 754 ₽. Сейчас — {money(a.total)}. В
                  расчёте Альфы учтены {money(a.costs.own)} за перевод себе и{" "}
                  {money(a.costs.cash)} за снятие. Фиксированная часть перевода
                  — 149 ₽. Пакет и порядок операций в исходном расчёте требуют
                  сверки.
                </p>
              </details>
            )}
          <PaymentOption option={b?.paymentOption} />
          {[a, b].filter(Boolean).map((r) => (
            <p key={r.bank} className="productHint">
              <b>{bankName(r.bank)}</b> · без доплаты {r.active - r.paid.length}{" "}
              из {r.active} направлений
              {r.paid.length
                ? " · с комиссией — " +
                  r.paid.map((k) => data.labels[k].toLowerCase()).join(", ")
                : ""}
              .{" "}
              {[base, rival][r.bank === "alfa" ? 0 : 1] === fit &&
                pick(r.bank, minimum)?.total < Number(r.total) && (
                  <>
                    Минимум по цене — {money(pick(r.bank, minimum).total)} на
                    пакете «{label(pick(r.bank, minimum))}».
                  </>
                )}
            </p>
          ))}
          {[a, b].filter(Boolean).map((r) => (
            <details key={r.bank} className="assumptions">
              <summary>
                {bankName(r.bank)} · {label(r)} · условия и документы
              </summary>
              <p>{r.note}</p>
              {Object.entries(r.terms).map(([k, rule]) => (
                <p key={k}>
                  <b>{data.labels[k]}</b> · {rule}
                </p>
              ))}
              <Sources refs={r.evidence} />
            </details>
          ))}
          <details className="assumptions">
            <summary>
              Все варианты для этого портрета ·{" "}
              {rows.filter((r) => available(r, access)).length}
            </summary>
            {rows
              .filter((r) => available(r, access))
              .map((r) => (
                <button
                  key={r.bank + label(r)}
                  className="planPick"
                  onClick={() =>
                    r.bank === "alfa"
                      ? onBase(label(r))
                      : onRival(r.bank, label(r))
                  }
                >
                  <span>
                    {bankName(r.bank)} · {label(r)}
                    {r.estimate && " · предварительно"}
                  </span>
                  <b>{money(r.total)}</b>
                  <ChevronRight size={14} />
                </button>
              ))}
          </details>
          {!changed && (
            <div className="profileHistory">
              <b>История выбранной пары</b>
              {history.length ? (
                history.map((h, i) => (
                  <div key={i}>
                    {h.date.slice(0, 10)} · {bankName(h.bank)} · {label(h)} ·{" "}
                    {money(h.before)} → {money(h.total)}
                  </div>
                ))
              ) : (
                <small>Стоимость пока не менялась.</small>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

export function usePortraits() {
  const { db } = useApp();
  return useLoad("profiles", pricingVersion(db));
}

export function MonthlyCosts({ data, error }) {
  const { bankName, go } = useApp();
  const [choice, choose] = useState("ip0");
  if (!data)
    return (
      <section className="card loadingCosts" role="status">
        {error || "Загружаем стоимость обслуживания…"}
      </section>
    );
  const presets = data.presets;
  const item = presets.find((r) => r.id === choice);
  if (!item) return null;
  const p = item.profile;
  const rows = data.prices.filter((r) => r.profile === choice && comparable(r));
  const prices = [...new Set(rows.map((r) => r.bank))].map((bank) =>
    rows.find((r) => r.bank === bank),
  );
  const base = prices.find((r) => r.bank === "alfa");
  const max = Math.max(1, ...prices.map((r) => Number(r.total)));
  const show = (r) => {
    const bank =
      r && r.bank !== "alfa"
        ? r.bank
        : prices.find((x) => x.bank !== "alfa")?.bank;
    settingsStore.setItem(
      preferenceKey,
      JSON.stringify({
        segment: p.segment,
        profileId: item.id,
        selected: presets
          .filter((t) => t.profile.segment === p.segment)
          .indexOf(item),
        base: minimum,
        bank,
        rival: minimum,
      }),
    );
    go("profiles");
  };
  return (
    <section className="card monthChart">
      <div className="spread">
        <h2>Стоимость месяца</h2>
        <button className="link" onClick={() => show()}>
          Все портреты <ArrowRight size={16} />
        </button>
      </div>
      <div className="chartFilters">
        <Select
          label="Портрет клиента"
          value={choice}
          onChange={choose}
          options={Object.fromEntries(
            presets.map(({ profile: q, id, name }) => [
              id,
              name ||
                q.segment +
                  " · " +
                  format(q.income) +
                  " ₽ · " +
                  q.payments +
                  (q.payments % 10 === 1 && q.payments % 100 !== 11
                    ? " платёж"
                    : q.payments % 10 >= 2 &&
                        q.payments % 10 <= 4 &&
                        !(q.payments % 100 >= 12 && q.payments % 100 <= 14)
                      ? " платежа"
                      : " платежей"),
            ]),
          )}
        />
        <small>
          {[
            p.own ? "Себе " + money(p.own) : "",
            p.person ? "Другим " + money(p.person) : "",
            p.cash ? "Снятие " + money(p.cash) : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </small>
      </div>
      {base && prices.length > 1 ? (
        <>
          <div className="costLine chartCaption">
            <span>Банк и пакет</span>
            <span />
            <span>За месяц</span>
            <span>К Альфе</span>
          </div>
          {prices.map((r) => (
            <button key={r.bank} className="costLine" onClick={() => show(r)}>
              <span className="flex">
                <Logo bank={r.bank} />
                <span>
                  {bankName(r.bank)}
                  <small>{label(r)}</small>
                </span>
              </span>
              <span className="costTrack" aria-hidden>
                <span
                  className={r.bank}
                  style={{ width: (100 * Number(r.total)) / max + "%" }}
                />
              </span>
              <b>{money(r.total)}</b>
              {r === base ? (
                <small>База</small>
              ) : (
                <Diff base={base} rival={r} />
              )}
            </button>
          ))}
          <small className="chartFoot">
            Минимум по сверенным пакетам, включая подписки и тарифы для
            действующих клиентов.
          </small>
        </>
      ) : (
        <p className="hint">Для сравнения не хватает сверенных сборников.</p>
      )}
    </section>
  );
}

function Watch({ initial, groups }) {
  const { db, submit, busy } = useApp();
  const [w, set] = useState({
    enabled: true,
    profiles: true,
    bank: "",
    group: "",
    days: 1,
    threshold: 0,
    ...initial,
  });
  const change = (k) => (v) => set({ ...w, [k]: v });
  return (
    <details className="watch">
      <summary>
        <Bell size={17} />
        Уведомления · {w.enabled ? "включены" : "выключены"}
      </summary>
      <p>
        В обзоре появятся изменения ставок и стоимости портретов. Если новый
        сборник ещё не сверили, расчёт пакета приостановится.
      </p>
      <div className="filters flex">
        <label>
          <input
            type="checkbox"
            checked={w.enabled}
            onChange={(e) => change("enabled")(e.target.checked)}
          />{" "}
          Показывать баннер
        </label>
        <Select
          label="Следить за банком"
          options={{ "": "Все банки", ...bankOptions(db) }}
          value={w.bank}
          onChange={change("bank")}
        />
        <Select
          label="Следить за группой"
          options={{ "": "Все группы", ...groups }}
          value={w.group}
          onChange={change("group")}
        />
        <Select
          label="Период оповещения"
          options={{ 1: "За сутки", 7: "7 дней", 30: "30 дней" }}
          value={w.days}
          onChange={(v) => change("days")(Number(v))}
        />
      </div>
      <div className="filters flex">
        <label>
          <input
            type="checkbox"
            checked={w.profiles}
            onChange={(e) => change("profiles")(e.target.checked)}
          />{" "}
          Изменения стоимости портретов
        </label>
        <label>
          Порог, ₽{" "}
          <input
            type="number"
            min={0}
            value={w.threshold}
            onChange={(e) =>
              change("threshold")(Math.max(0, Number(e.target.value)))
            }
          />
        </label>
        <Btn view="primary" disabled={busy} onClick={() => submit("watch", w)}>
          Сохранить
        </Btn>
      </div>
    </details>
  );
}

export function Alerts({ featured = [] }) {
  const { db, bankName, go } = useApp();
  const items = (db.alerts || []).filter(
    (item) =>
      item.type !== "rate" ||
      !featured.some((f) => f.eventKey === item.eventKey),
  );
  if (!items.length) return null;
  return (
    <section className="card alertBox">
      <div className="spread">
        <h2>
          <Bell size={19} /> Изменения по подписке · {items.length}
        </h2>
        <button className="link" onClick={() => go("knowledge")}>
          Настроить <SlidersHorizontal size={15} />
        </button>
      </div>
      {items.map((r, i) => {
        const detail =
          r.type === "missing"
            ? r.plan +
              (r.partial
                ? " · для части сценариев нет подтверждённой цены"
                : " · нужна сверка редакции для расчёта")
            : r.type === "profile"
              ? label(r) +
                " · " +
                r.title +
                " · " +
                r.groups.join(", ") +
                " · " +
                money(r.before) +
                " → " +
                money(r.total)
              : r.plan +
                " · " +
                (db.services[r.service]?.[0] || r.group) +
                " · " +
                (bandSummary(r) ||
                  (r.before !== r.amount
                    ? money(r.before, r.service, r.unit) +
                      " → " +
                      money(r.amount, r.service, r.unit)
                    : r.kind === "Лимит"
                      ? "Лимит " +
                        (r.beforeRules?.limit == null
                          ? "—"
                          : format(r.beforeRules.limit)) +
                        " → " +
                        (r.limit == null ? "—" : format(r.limit))
                      : r.kind)) +
                (r.start ? " · с " + dayLabel(r.start) : "") +
                (r.areas?.length > 1
                  ? " · " + r.areas.map((x) => x.region).join(", ")
                  : "");
        return (
          <div className="alertRow" key={i}>
            <Logo bank={r.bank} />
            <button
              onClick={() => {
                if (r.type === "profile") {
                  const prefs = JSON.parse(
                    settingsStore.getItem(preferenceKey) || "{}",
                  );
                  const selection =
                    r.bank === "alfa"
                      ? { base: label(r) }
                      : { bank: r.bank, rival: label(r) };
                  settingsStore.setItem(
                    preferenceKey,
                    JSON.stringify({
                      ...prefs,
                      ...selection,
                      access: "",
                      band: "",
                      profileId: r.profile,
                      segment: r.profile.startsWith("ip") ? "ИП" : "ЮЛ",
                    }),
                  );
                }
                go(
                  r.type === "rate"
                    ? "history"
                    : r.type === "missing" && !r.partial
                      ? "docs"
                      : "profiles",
                );
              }}
            >
              {bankName(r.bank)} · {detail}
            </button>
            {r.type === "rate" ? (
              <>
                {r.previous && (
                  <External href={"/api/file/" + r.previous}>Было</External>
                )}
                <External href={"/api/file/" + r.doc}>Стало</External>
              </>
            ) : (
              <>
                {r.beforeDocs?.map((k, j) => (
                  <External key={k} href={"/api/file/" + k}>
                    Было {j + 1}
                  </External>
                ))}
                {r.docs.map((k, j) => (
                  <External key={k} href={"/api/file/" + k}>
                    {r.type === "missing" ? "Архив" : "Стало"} {j + 1}
                  </External>
                ))}
              </>
            )}
          </div>
        );
      })}
    </section>
  );
}

const kinds = {
  rules: "Правило расчёта",
  active: "Сверенная ставка",
  review: "На проверке",
};
const contextNames = {
  plan: "пакет",
  segment: "тип клиента",
  region: "регион",
  currency: "валюта",
  unit: "единица измерения",
  period: "период",
  start: "дата начала",
};
const concepts = {
  own: "ИП себе",
  notifications: "Оповещения",
  credit: "Зачисления",
  trade: "Валютный контроль",
  services: "Сервисы для бизнеса",
};
function charges(r, currency) {
  const unit = currency === "RUB" ? "₽" : currency || "";
  const cash = (v) => format(v) + (unit ? " " + unit : "");
  return [
    r.fixed != null && cash(r.fixed),
    r.percent != null && money(r.percent, null, "%"),
    r.minimum != null && "от " + cash(r.minimum),
    r.maximum != null && "до " + cash(r.maximum),
  ]
    .filter(Boolean)
    .join(" · ");
}
function Audit({ audit }) {
  const { before, after } = audit.migration || {};
  return (
    <details className="kbAudit">
      <summary>Как собрана база</summary>
      <p>
        Уникальных файлов в работе · {format(audit.files)}. Проиндексировано
        разделов и строк · {format(audit.sections)}. Осталось заданий на разбор
        · {format(audit.queue)}.
      </p>
      {before && (
        <p>
          При объединении убрали {format(before.documents - after.documents)}{" "}
          повторных копий сборников, {format(before.review - after.review)}{" "}
          повторов условий и {format(before.queue - after.queue)} лишних
          заданий. Исходные адреса доступны в сборниках.
        </p>
      )}
      {audit.recovered > 0 && (
        <p>
          Из предыдущих редакций восстановлено условий ·{" "}
          {format(audit.recovered)}. Для каждого проверили совпадение страницы,
          цитаты и чисел.
        </p>
      )}
      <p>
        Совпадения по названию требуют сверки. В сравнении участвуют только
        проверенные данные.
      </p>
    </details>
  );
}
function entry(r, d, db, groups) {
  const service = r.service,
    bank = d?.bank || r.bank,
    doc = d?.id || r.doc;
  const group = groups[service] || "Другие услуги";
  const price = charges(r, r.currency);
  const rule = [
    r.individual
      ? "Индивидуально"
      : r.amount != null
        ? money(r.amount, service, r.unit)
        : r.tiers?.length
          ? "По диапазонам"
          : price || "Требуется сверка",
    (r.amount != null || r.tiers?.length) && price,
    r.limit != null ? "Лимит " + format(r.limit) : "",
    r.exception,
    r.note,
  ]
    .filter(Boolean)
    .join(" · ");
  const loc = r.loc || "";
  return {
    bank,
    plan: r.plan || "Пакет не определён",
    label: r.name || db.services[service]?.[0],
    service,
    group,
    rule,
    segment: [r.segment || "Не указан", r.region].filter(Boolean).join(" · "),
    row: r,
    doc,
    evidence: [
      {
        title: d?.title || r.plan,
        date: (d?.date || r.observed || "").slice(0, 10),
        loc,
        url:
          "/api/file/" +
          doc +
          (loc.startsWith("Стр. ") ? "#page=" + loc.split(" ")[1] : ""),
      },
    ],
  };
}
export function Knowledge() {
  const { db, show, bankName, go, initialBank } = useApp();
  const [data, error] = useLoad("knowledge", db);
  const registry = React.useMemo(() => {
    if (!data) return [];
    const confirmed = new Map(db.rows.map((r) => [r.id, r]));
    const docs = new Map(db.docs.map((d) => [d.id, d]));
    const rows = new Map(
      db.docs
        .filter((d) => d.active)
        .flatMap((d) => d.rows.map((r) => [r.id, r])),
    );
    return data.records.flatMap((meta) => {
      if (meta.kind === "rules") return [meta];
      const row = (meta.kind === "active" ? confirmed : rows).get(meta.rowId);
      if (
        !row ||
        (meta.kind === "review" && (row.approved || row.status === "rejected"))
      )
        return [];
      return [{ ...entry(row, docs.get(meta.doc), db, data.groups), ...meta }];
    });
  }, [data, db]);
  const [bank, setBank] = useState(initialBank),
    [group, setGroup] = useState(""),
    [stage, mode] = useState("rules"),
    [q, set] = useState(""),
    [page, jump] = useState(0);
  useEffect(() => jump(0), [q, bank, group, stage]);
  if (!data)
    return <section className="card">{error || "Загружаем базу…"}</section>;
  const groups = arrayOptions(
    [...new Set([...Object.values(data.groups), "Другие услуги"])].sort(),
  );
  const records =
    stage === "all" ? registry : registry.filter((r) => r.kind === stage);
  const search = q.trim().toLowerCase();
  const items = records.filter(
    (r) =>
      (!bank || bank === r.bank) &&
      (!group || group === r.group) &&
      (!search ||
        [
          r.group,
          r.label,
          r.plan,
          r.rule,
          r.row?.quote,
          r.row?.clause,
          r.segment,
          concepts[r.service],
          db.services[r.service]?.[0],
          bankName(r.bank),
        ]
          .join(" ")
          .toLowerCase()
          .includes(search)),
  );
  const count = new Set(items.map((r) => r.bank)).size;
  const total = Math.max(1, Math.ceil(items.length / 30));
  return (
    <section className="card knowledge">
      <div className="spread">
        <h2>Тарифные решения</h2>
        <button className="link" onClick={() => go("profiles")}>
          Сравнить по портретам <ArrowRight size={16} />
        </button>
      </div>
      <div className="spread kbTools">
        <Watch initial={data.watch} groups={groups} />
        <Audit audit={data.audit} />
      </div>
      <div className="switcher">
        {Object.entries({
          rules: "Правила расчёта",
          active: "Сверенные ставки",
          review: "На проверке",
          all: "Все записи",
        }).map(([v, n]) => (
          <button key={v} aria-pressed={stage === v} onClick={() => mode(v)}>
            {n}
          </button>
        ))}
      </div>
      <div className="filters flex">
        <input
          type="search"
          placeholder="Пакет или услуга"
          value={q}
          aria-label="Поиск по базе"
          onChange={(e) => set(e.target.value)}
        />
        <Select
          label="Группа услуг"
          options={{ "": "Все группы", ...groups }}
          value={group}
          onChange={setGroup}
        />
        <Select
          label="Банк в базе"
          options={{ "": "Все банки", ...bankOptions(db) }}
          value={bank}
          onChange={setBank}
        />
        <small>
          Записей {format(items.length)} · Банков {count}
        </small>
      </div>
      <p className="hint">
        {stage === "all"
          ? "У каждой записи указан статус. Условия на проверке пока не влияют на стоимость портретов."
          : stage === "rules"
            ? "Стоимость за активный месяц по сверенным сборникам."
            : stage === "active"
              ? "Подтверждённые условия на сегодня. Если срок действия неизвестен, сравнение ставок на дату ограничено."
              : "Результаты извлечения из сборников. Не участвуют в расчёте до сверки."}
      </p>
      <div className="knowledgeGrid headings">
        <span>Банк и пакет</span>
        <span>Группа и услуга</span>
        <span>Клиент</span>
        <span>Условия</span>
      </div>
      {items.slice(page * 30, page * 30 + 30).map((r, i) => (
        <details
          className="knowledgeRow"
          key={[
            stage,
            r.kind,
            r.bank,
            r.service,
            r.plan,
            r.rowId || r.decision,
            i,
          ].join("|")}
        >
          <summary className="knowledgeGrid">
            <span className="flex">
              <Logo bank={r.bank} />
              <span>
                <b>{bankName(r.bank)}</b>
                <small>{r.plan}</small>
              </span>
            </span>
            <span>
              {r.group}
              <small>{r.label}</small>
              {r.suggested && (
                <small>
                  Возможно ·{" "}
                  {concepts[r.service] || db.services[r.service]?.[0]}
                </small>
              )}
            </span>
            <span>{r.segment}</span>
            <span>
              {stage === "all" && (
                <small className={r.kind === "review" ? "pendingLabel" : ""}>
                  {kinds[r.kind]}
                </small>
              )}
              {r.rule}
            </span>
            <ChevronRight size={16} />
          </summary>
          <div className="knowledgeText">
            {r.row && (
              <>
                <p>
                  {r.row.clause && <b>Пункт {r.row.clause} · </b>}
                  {r.row.quote}
                </p>
                {r.row.tiers?.map((t, j) => (
                  <p key={j}>
                    {[
                      t.lower != null && "От " + format(t.lower),
                      t.upper != null && "до " + format(t.upper),
                      charges(t, r.row.currency),
                      t.condition,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                ))}
                {r.missing?.length > 0 && (
                  <p className="hint">
                    Для сравнения нужно уточнить ·{" "}
                    {r.missing.map((k) => contextNames[k]).join(", ")}
                  </p>
                )}
                {r.multiple && (
                  <p className="hint">
                    У этой услуги несколько вариантов условий. Сверьте сроки и
                    применимость.
                  </p>
                )}
                {r.row.start && (
                  <p>
                    Действует с {r.row.start} {r.row.end && "до " + r.row.end}
                  </p>
                )}
                <button
                  className="link"
                  onClick={() =>
                    show(
                      r.kind === "review"
                        ? {
                            type: "map",
                            id: r.doc,
                            row: r.suggested
                              ? { ...r.row, service: r.service }
                              : r.row,
                          }
                        : { type: "rate", row: r.row },
                    )
                  }
                >
                  {r.kind === "review"
                    ? "Проверить условие"
                    : "Карточка ставки"}{" "}
                  →
                </button>
              </>
            )}
            <Sources refs={r.evidence} />
          </div>
        </details>
      ))}
      {!items.length && (
        <p className="hint">
          В выбранной группе нет записей с такими параметрами.
        </p>
      )}
      {total > 1 && (
        <div className="spread pagination">
          <Btn disabled={page === 0} onClick={() => jump(page - 1)}>
            Назад
          </Btn>
          <small>
            {page + 1} из {total}
          </small>
          <Btn disabled={page + 1 >= total} onClick={() => jump(page + 1)}>
            Дальше
          </Btn>
        </div>
      )}
    </section>
  );
}
