import { settingsStore } from "./ui";
import { pricingVersion } from "./portraitModel";
import { PaymentOption } from "./PaymentOption";
import { PriceSources } from "./PriceSources";
import React, { useEffect, useState } from "react";
import { ChevronDown, ArrowDown } from "lucide-react";
import { useApp, api, Select, Logo, money, External } from "./ui";

const storageKey = "radar.month.1";
function defaults() {
  return {
    plan: "",
    income: 500000,
    payments: 10,
    card: 0,
    segment: "ЮЛ",
    region: "Москва",
    young_ip: false,
  };
}
function initial() {
  const profile = defaults();
  try {
    return { ...profile, ...JSON.parse(settingsStore.getItem(storageKey)) };
  } catch {
    return profile;
  }
}

function Offer({ row: r, base = false, payments, open, toggle }) {
  const { bankName } = useApp();
  const delta = Number(r.delta);
  const free =
    r.free == null
      ? "Без лимита"
      : r.free === 0
        ? money(r.price) + " за платёж"
        : r.free + " в пакете, далее " + money(r.price);
  return (
    <div
      className={"offer" + (base ? " baseline" : "")}
      data-bank={r.bank}
      data-plan={r.plan}
    >
      <button className="offerGrid" aria-expanded={open} onClick={toggle}>
        <span className="flex">
          <Logo bank={r.bank} />
          <span>
            <b>{bankName(r.bank)}</b>
            <small>{r.plan}</small>
          </span>
        </span>
        <span>{money(r.monthly)}</span>
        <span>{money(r.credit)}</span>
        <span>
          {money(r.transfers)}
          <small>{free}</small>
        </span>
        <b>{money(r.total)}</b>
        {base ? (
          <b>{r.missingFee ? "Частично" : "База"}</b>
        ) : r.delta == null ? (
          <b aria-label="Разница не рассчитана">—</b>
        ) : (
          <b className={delta < 0 ? "cheaper" : delta > 0 ? "costlier" : ""}>
            {delta > 0 ? "+" : ""}
            {money(delta)}
          </b>
        )}
        <ChevronDown size={16} />
      </button>
      {open && (
        <div className="offerDetail">
          <div>
            Пакет — {money(r.monthly)}, зачисления — {money(r.credit)}, платежи
            — {money(r.transfers)}.{" "}
            {r.free === null ? (
              "Без лимита."
            ) : (
              <>
                {Math.min(payments, r.free)} из {payments} бесплатно,{" "}
                {Math.max(0, payments - r.free)} × {money(r.price)} за
                остальные.
              </>
            )}{" "}
            {r.note}
          </div>
          <PaymentOption option={r.paymentOption} />
          <div className="flex">
            {r.evidence.map((e) => (
              <External key={e.url} href={e.url}>
                {r.bank === "sber" && r.paymentOption
                  ? e.doc === r.evidence[0].doc
                    ? "Подписка · "
                    : "Лимиты · "
                  : r.bank === "tochka"
                    ? e.doc === r.evidence[0].doc
                      ? "Лицензия · "
                      : "Банк · "
                    : ""}
                {e.loc}
              </External>
            ))}
          </div>
          <small>
            Дата получения документов ·{" "}
            {[
              ...new Set(
                r.evidence.map((e) => e.date.split("-").reverse().join(".")),
              ),
            ].join(", ")}
          </small>
        </div>
      )}
    </div>
  );
}

export function Scenario() {
  const { db, bankName, go, initialBank } = useApp();
  const [q, set] = useState(initial),
    [response, update] = useState(null),
    [bank, pick] = useState(initialBank),
    [error, fail] = useState("");
  // A fresh request unmounts the offers to keep old amounts off screen.
  // Remember which explanations the analyst is comparing, never their prices.
  const [expanded, setExpanded] = useState({});
  function disclosure(row) {
    const key = JSON.stringify([row.bank, row.plan]);
    return {
      open: !!expanded[key],
      toggle: () => setExpanded((old) => ({ ...old, [key]: !old[key] })),
    };
  }
  function reset() {
    set(defaults());
    update(null);
    setExpanded({});
    pick("");
  }
  const version = pricingVersion(db);
  const data = response?.revision === version ? response : null;
  useEffect(() => {
    let stale = false;
    fail("");
    const timer = setTimeout(() => {
      if ([q.income, q.card, q.payments].some((v) => v === "")) {
        fail("Заполните все три поля. Если операций нет, укажите 0.");
        return;
      }
      api("scenario", {
        ...q,
        income: Number(q.income),
        payments: Number(q.payments),
        card: Number(q.card),
      })
        .then((value) => {
          if (stale) return;
          update({ ...value, revision: version });
          try {
            settingsStore.setItem(storageKey, JSON.stringify(q));
          } catch {
            // Расчёт доступен и при отключённом локальном хранилище.
          }
        })
        .catch((e) => {
          if (!stale) fail(e.message);
        });
    }, 140);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [q, version]);
  const change = (key) => (value) => {
    set({ ...q, [key]: value });
    update(
      (old) =>
        old && {
          ...old,
          base: null,
          offers: [],
          error: "",
          excludedSources: [],
        },
    );
  };
  const base = data?.base,
    offers = data?.offers || [],
    shown = offers.filter((o) => !bank || o.bank === bank);
  const numeric = (key, title, max) => (
    <label>
      {title}
      <input
        type="number"
        step="1"
        inputMode="numeric"
        min="0"
        max={max}
        value={q[key]}
        onChange={(e) => change(key)(e.target.value)}
      />
    </label>
  );
  return (
    <section className="card scenario">
      <div className="spread">
        <h2>РКО за месяц</h2>
        <button
          className="link"
          onClick={() =>
            document
              .getElementById("rates")
              .scrollIntoView({ behavior: "auto" })
          }
        >
          К ставкам по услугам <ArrowDown size={16} />
        </button>
      </div>
      <div className="scenarioFields">
        <div>
          Пакет Альфа-Банка
          <Select
            label="Пакет Альфа-Банка"
            options={{
              ...(q.plan && !data?.plans?.includes(q.plan)
                ? { [q.plan]: q.plan + " · недоступен" }
                : {}),
              ...Object.fromEntries((data?.plans || []).map((p) => [p, p])),
            }}
            value={q.plan || data?.plans[0] || ""}
            onChange={change("plan")}
          />
        </div>
        {numeric("income", "Поступления, ₽", 1e10)}
        {numeric("payments", "Внешние платежи, шт.", 1e6)}
        {numeric("card", "Покупки по бизнес-карте за прошлый месяц, ₽", 1e10)}
      </div>
      <div className="flex filters">
        <Select
          label="Тип клиента"
          value={q.segment}
          options={{ ЮЛ: "Юридическое лицо", ИП: "ИП" }}
          onChange={change("segment")}
        />
        <Select
          label="География расчёта"
          value={q.region}
          options={{ Москва: "Москва", "": "Без региональных пакетов" }}
          onChange={change("region")}
        />
        <Select
          label="Конкурент"
          value={bank}
          options={{
            "": "Все конкуренты",
            ...Object.fromEntries(
              Object.keys(db.banks)
                .filter((k) => k !== "alfa")
                .map((k) => [k, bankName(k)]),
            ),
          }}
          onChange={pick}
        />
        {q.segment === "ИП" && (
          <label>
            <input
              type="checkbox"
              checked={q.young_ip}
              onChange={(e) => change("young_ip")(e.target.checked)}
            />{" "}
            При подключении ИП не старше 90 дней
          </label>
        )}
      </div>
      {data && (
        <details className="assumptions">
          <summary>Условия расчёта без акций</summary>
          <p>
            {data.assumptions} У Точки учтена лицензия. У ВБ Банка расчёт для
            клиентов без льгот продавцов и ПВЗ. Региональные пакеты
            Райффайзенбанка рассчитаны для действующих клиентов в Москве. Для
            просмотра формулы и страниц PDF нажмите на строку.
          </p>
        </details>
      )}
      <PriceSources rows={data?.excludedSources} bank={bank} />
      {error || data?.error ? (
        <p role="alert">
          {error || data.error}{" "}
          {error && (
            <button
              className="link"
              type="button"
              onClick={() => set({ ...q })}
            >
              Повторить расчёт
            </button>
          )}{" "}
          <button className="link" onClick={reset}>
            Сбросить
          </button>
        </p>
      ) : !base ? (
        <p>Считаем стоимость…</p>
      ) : (
        <>
          {base.missingFee && (
            <p className="productHint">
              {base.missingFee} Сравнение с другими банками приостановлено.
            </p>
          )}
          <div className="offerGrid headings">
            <span>Банк и пакет</span>
            <span>Пакет</span>
            <span>Зачисления</span>
            <span>Платежи</span>
            <span>За месяц</span>
            <span>К Альфе</span>
            <span />
          </div>
          <Offer
            key={base.plan}
            row={base}
            {...disclosure(base)}
            payments={data.profile.payments}
            base
          />
          <div className="offerList">
            {shown.map((o) => (
              <Offer
                key={o.bank + o.plan}
                row={o}
                {...disclosure(o)}
                payments={data.profile.payments}
              />
            ))}
          </div>
          {!shown.length && (
            <p>
              Для расчёта нет сверенного набора условий.{" "}
              <button className="link" onClick={() => go("docs")}>
                Посмотреть доступные материалы →
              </button>
            </p>
          )}
          <div className="spread footnote">
            <small>
              Пакетов конкурентов · {shown.length}.{" "}
              {!base.missingFee && "Минус означает, что у конкурента дешевле."}
            </small>
            <button className="link" onClick={reset}>
              Сбросить
            </button>
          </div>
        </>
      )}
    </section>
  );
}
