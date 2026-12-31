import { useDirectory } from "./ComparisonGroups";
import { adjacentEvents } from "./useNewsFilters";
import { PortfolioInput } from "./PortfolioFields";
import Dictation from "./Dictation";
import TaskCashflow, { flowError } from "./TaskCashflow";
import React, { useRef, useState } from "react";
import {
  CalendarClock,
  ChevronDown,
  Save,
  Play,
  SlidersHorizontal,
} from "lucide-react";
import { Btn, useApp } from "./ui";
import EditionFields, {
  amountOf,
  editionLabel,
  editionGoal,
  editionError,
} from "./EditionFields";

export const products = {
  rko: "РКО",
  savings: "Накопительный счёт",
  deposit: "Депозит",
  overnight: "Овернайт",
  tax: "Налоговая копилка",
};
export const days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
export const modes = {
  once: "Один раз",
  weekly: "По расписанию",
  event: "Через интервал",
};
export const formats = {
  report: "Отчёт с источниками",
  brief: "Короткая сводка",
  table: "Таблица",
};
export const notices = {
  always: "После каждой проверки",
  condition: "Когда сработает условие",
  silent: "Без уведомлений",
};
export const noticeOf = (t) =>
  t.notify === "silent"
    ? "silent"
    : t.condition && t.notify !== "always"
      ? "condition"
      : "always";
export const rankOf = (kind) => kind === "rank" || kind === "rank_enter";
const rateOf = (kind) =>
  ["rate_above", "rate_below", "rate_at_least", "rate_at_most"].includes(kind);
const metricOf = (kind) => rankOf(kind) || rateOf(kind);
export const newsTopics = {
  main: "Сигналы рынка",
  tariff: "Тарифы",
  product: "Продукты",
  market: "Рынок и регулирование",
  review: "На проверку",
  ignore: "Вне темы",
  ...adjacentEvents,
  all: "Вся лента",
};

export function newsOnly(task) {
  const filter = task.condition?.kind;
  return (
    (!filter || filter === "news" || filter === "changed") &&
    ((task.sources?.length === 1 && task.sources[0] === "news") ||
      (!task.sources?.length && filter === "news")) &&
    !task.page &&
    !task.portfolio &&
    !task.skill &&
    !task.browser &&
    !task.connector
  );
}
export function sitesOnly(task) {
  return (
    task.sources?.length === 1 &&
    task.sources[0] === "sites" &&
    (!task.condition || task.condition.kind === "changed") &&
    !task.page &&
    !task.portfolio &&
    !task.skill &&
    !task.browser &&
    !task.connector
  );
}
export const fees = {
  person: ["Перевод физлицу", "%"],
  own: ["Перевод ИП себе", "%"],
  cash: ["Внесение наличных", "%"],
  withdraw: ["Снятие наличных", "%"],
  payment: ["Платёж сверх лимита", "₽/платёж"],
  monthly: ["Ведение счёта", "₽/мес."],
  opening: ["Открытие счёта", "₽"],
  notifications: ["Оповещения", "₽/мес."],
  sbp: ["СБП", "%"],
  acquiring: ["Торговый эквайринг", "%"],
  online: ["Интернет-эквайринг", "%"],
};
export const conditions = {
  page_minimum: "Изменилась минимальная сумма на странице",
  page_rate: "Изменилась ставка на странице",
  changed: "Изменились материалы",
  fee_above: "Комиссия РКО стала выше порога",
  fee_below: "Комиссия РКО стала ниже порога",
  news: "Появилась публикация",
  rank: "Банк вышел из топа",
  rank_enter: "Банк вошёл в топ",
  rate_at_least: "Ставка достигла порога или стала выше",
  rate_at_most: "Ставка снизилась до порога или ниже",
  rate_above: "Ставка стала выше порога",
  rate_below: "Ставка стала ниже порога",
};
const readers = {
  rates: "Ставки РКО",
  changes: "Изменения РКО",
  sites: "Изменения на сайтах банков",
  placement: "Расчёт накоплений",
  news: "Публикации",
  coverage: "Проверки источников",
  documents: "Поиск в документах",
};
const zones = [
  "Europe/Kaliningrad",
  "Europe/Moscow",
  "Europe/Samara",
  "Asia/Yekaterinburg",
  "Asia/Omsk",
  "Asia/Krasnoyarsk",
  "Asia/Irkutsk",
  "Asia/Yakutsk",
  "Asia/Vladivostok",
  "Asia/Magadan",
  "Asia/Kamchatka",
];
const localNames = [
  "Калининград",
  "Москва",
  "Самара",
  "Екатеринбург",
  "Омск",
  "Красноярск",
  "Иркутск",
  "Якутск",
  "Владивосток",
  "Магадан",
  "Камчатка",
];
const personal = "Личное пространство";

export function initial(goal = "") {
  return {
    title: goal.trim().slice(0, 100),
    goal,
    products: [],
    group: "",
    banks: [],
    sources: [],
    query: "",
    area: "",
    segment: "",
    terms: {
      amount: "1000000",
      currency: "RUB",
      days: 30,
      share: "6",
      eligible: "ip",
      start: null,
    },
    format: "report",
    when: {
      kind: "once",
      clock: "09:00",
      day: null,
      days: [0, 1, 2, 3, 4, 5, 6],
      zone: "Europe/Moscow",
      interval: 60,
    },
    condition: null,
    page: "",
    notify: "auto",
    steps: 3,
    tokens: 18000,
    browser: false,
    model: false,
    skill: null,
    connector: null,
    requireConnector: false,
  };
}

export function editionTemplate(options) {
  const bank = Object.keys(options)[0];
  const edition = {
    bank,
    effective: options[bank].effective,
    amount: null,
    package: null,
  };
  const task = initial(editionGoal(edition));
  return {
    ...task,
    title: editionLabel(edition),
    edition,
    products: ["savings"],
    banks: [bank],
    sources: ["placement"],
    steps: 1,
    when: { ...task.when, kind: "event" },
    condition: { kind: "changed" },
  };
}

function Menu({ label, value, choices, onChange, ...rest }) {
  return (
    <label>
      {label}
      <select
        aria-label={label}
        value={value ?? ""}
        {...rest}
        onChange={(e) => onChange(e.target.value)}
      >
        {Object.entries(choices).map(([key, v]) => (
          <option value={key} key={key}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
}
function Checks({ label, items, selected, change }) {
  return (
    <fieldset className="taskChecks">
      <legend>{label}</legend>
      <div>
        {Object.entries(items).map(([k, v]) => (
          <label key={k}>
            <input
              type="checkbox"
              checked={selected.includes(k)}
              onChange={(e) =>
                change(
                  e.target.checked
                    ? [...selected, k]
                    : selected.filter((x) => x !== k),
                )
              }
            />
            {v}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export default function TaskEditor({
  seed,
  team,
  list,
  groups: loadedGroups,
  editions = {},
  busy,
  save,
  cancel,
}) {
  const { db } = useApp();
  const [voice, talk] = useState(false);
  const [value, change] = useState(seed.task);
  const [owner, setOwner] = useState(team);
  const alternate = useDirectory(owner || "", team !== owner);
  const groups = owner === team ? loadedGroups : alternate.groups;
  const stamp = useRef(crypto.randomUUID());
  const set = (delta) => change((prev) => ({ ...prev, ...delta }));
  const terms = (delta) => set({ terms: { ...value.terms, ...delta } });
  const timing = (delta) => set({ when: { ...value.when, ...delta } });
  const event = (delta) => set({ condition: { ...value.condition, ...delta } });
  const bankNames = Object.fromEntries(
    Object.entries(db.banks).map(([b, [v]]) => [b, v]),
  );
  const snapshot = groups.find(
    (g) =>
      g.name === value.group && g.banks.join(",") === value.banks.join(","),
  );
  const detached = value.group && !snapshot;
  const ownership = {
    "": personal,
    ...Object.fromEntries(
      list.spaces.filter((t) => t.edit).map((t) => [t.id, t.name]),
    ),
  };
  const belongs = (x) => !owner || x.team === owner;
  const available = list.spaces.find((x) => x.id === owner);
  const models = (!owner || available?.model) && list.model;
  const browser = list.browser && (!owner || available?.browser);
  const c = value.condition,
    w = value.when,
    t = value.terms;
  const recurring = w.kind === "weekly";
  const [acceptedGoal, accept] = useState(null);
  const targets = value.banks.length
    ? Object.fromEntries(
        Object.entries(bankNames).filter(([k]) => value.banks.includes(k)),
      )
    : bankNames;
  const hasMinimum =
    sitesOnly(value) &&
    value.banks.length === 1 &&
    value.banks[0] === "sber" &&
    value.products.length === 1 &&
    value.products[0] === "overnight";
  const watching = metricOf(c?.kind);
  const editionProblem = editionError(value.edition, editions);
  const marginal = c?.fee?.monthly_rub != null;
  const monthlyAmount = marginal ? String(c.fee.monthly_rub).trim() : "";
  const volumeProblem =
    marginal &&
    !/^(?:[1-9]\d{0,11}|[1-9]\d{0,2}(?:[ \u00a0\u202f]\d{3}){1,3})$/.test(
      monthlyAmount,
    )
      ? "Введите целую сумму от 1 до 999 999 999 999 ₽. Пробелами можно отделять тысячи."
      : "";
  const readsNews = value.sources.includes("news") || c?.kind === "news";
  const filter = value.newsFilter;
  const watchError =
    (filter && !readsNews
      ? "Добавьте публикации в источники или уберите фильтры Market Watch."
      : "") ||
    volumeProblem ||
    editionProblem ||
    (!watching
      ? ""
      : !targets[c.bank]
        ? "Укажите, за каким банком из выборки следить."
        : rankOf(c.kind) && Object.keys(targets).length <= Number(c.threshold)
          ? "В сравнении должно быть больше банков, чем мест в топе."
          : rankOf(c.kind) && value.portfolio
            ? ""
            : value.products.length !== 1 || value.products[0] === "rko"
              ? "Для наблюдения за ставкой или доходом выберите один продукт накоплений. По РКО можно следить за местом в рейтинге расходов."
              : "");
  const unclearCondition =
    c?.kind === "changed" &&
    /(?:выпадет из|выйдет из|входит в|перестанет входить|войд[её]т в|тройк|пят[её]рк|выше|ниже|больше|меньше|превысит|если.+%|топ[- ]?\d)/iu.test(
      value.goal,
    );

  const needsReview = unclearCondition && acceptedGoal !== value.goal;
  const unit = fees[c?.fee?.service]?.[1];
  const wrongFeeProduct =
    !!c?.fee &&
    (value.products.length !== 1 ||
      value.products[0] !== "rko" ||
      value.portfolio != null);
  const placement = value.products.some((p) => p !== "rko");
  const currency = value.products.includes("tax");
  const canCalculate =
    metricOf(c?.kind) ||
    value.sources.includes("placement") ||
    (!value.sources.length && c?.kind !== "news");
  const movementIssue = flowError(value, canCalculate);
  const zeroStart =
    currency && value.products.length === 1 && !!t.tax_flows?.length;
  const mandatory =
    Number(!!value.portfolio) +
    Number(!!value.page) +
    Number(value.browser) +
    Number(!!value.connector) +
    Number(!!value.skill);
  const needs =
    value.sources.length +
    (c?.fee && !value.sources.includes("rates")
      ? 1
      : c?.kind === "news" && !value.sources.includes("news")
        ? 1
        : c?.bank && !value.portfolio && !value.sources.includes("placement")
          ? 1
          : 0);
  const min = Math.max(1, mandatory + needs);
  function submit(e) {
    e.preventDefault();
    const action = e.nativeEvent.submitter?.value;
    if (
      busy ||
      voice ||
      !action ||
      wrongFeeProduct ||
      movementIssue ||
      watchError ||
      (action === "confirm" && needsReview) ||
      (value.portfolio && value.portfolio.terms.region.trim().length < 2)
    )
      return;
    if (
      action === "draft" &&
      seed.status === "active" &&
      !window.confirm(
        "Сохранить черновик и остановить следующие запуски этого задания?",
      )
    )
      return;
    const task = {
      ...value,
      ...(marginal
        ? {
            condition: {
              ...c,
              fee: {
                ...c.fee,
                monthly_rub: Number(monthlyAmount.replace(/\s/g, "")),
              },
            },
          }
        : {}),
      steps: Number(value.steps),
      tokens: Number(value.tokens),
      terms: {
        ...t,
        days: Number(t.days),
        ...(t.tax_flows
          ? {
              tax_flows: t.tax_flows.map((row) => ({
                ...row,
                offset: Number(row.offset),
              })),
            }
          : {}),
      },
      ...(value.edition
        ? {
            edition: {
              ...value.edition,
              amount: amountOf(value.edition.amount) || null,
            },
          }
        : {}),
      when: { ...w, interval: Number(w.interval) },
    };
    save({
      action,
      id: seed.id || null,
      version: seed.version || 0,
      requestId: stamp.current,
      team: owner || null,
      task,
    });
  }
  function kind(k) {
    set({
      when: { ...w, kind: k, day: null },
      condition:
        k === "once"
          ? null
          : c ||
            (k === "event" && value.notify !== "silent"
              ? { kind: "changed", threshold: "3", bank: null }
              : null),
      notify: value.notify === "silent" ? "silent" : "auto",
    });
  }
  return (
    <form className="taskEditor taskSurface" onSubmit={submit}>
      <div className="taskHeading">
        <h2>{seed.id ? "Изменить задание" : "Черновик задания"}</h2>
        <button className="link" type="button" disabled={busy} onClick={cancel}>
          Отменить
        </button>
      </div>
      <div className="taskFields">
        <label>
          Название задания
          <input
            required
            minLength={2}
            maxLength={130}
            value={value.title}
            onChange={(e) => set({ title: e.target.value })}
          />
        </label>
        <Menu
          label="Владелец"
          choices={ownership}
          value={owner}
          disabled={!!seed.id}
          onChange={(id) => {
            setOwner(id);
            set({
              ...(value.group
                ? {
                    group: "",
                    banks: [],
                    ...(value.portfolio
                      ? { portfolio: { ...value.portfolio, fixed: {} } }
                      : {}),
                  }
                : {}),
              connector: null,
              requireConnector: false,
              skill: null,
              model: false,
              browser: false,
              page: "",
            });
          }}
        />
        <label className="taskWide">
          Цель исследования
          <textarea
            rows={3}
            required
            minLength={2}
            maxLength={2400}
            value={value.goal}
            onChange={(e) => set({ goal: e.target.value })}
          />
        </label>
      </div>
      <Dictation
        value={value.goal}
        change={(goal) => set({ goal })}
        onBusy={talk}
        disabled={busy}
      />
      {hasMinimum && (
        <div className="taskFields">
          <Menu
            label="За каким минимумом следить"
            value={value.query}
            choices={{
              "": "С подпиской и без неё",
              "СберБизнес Прайм": "С платной подпиской СберБизнес Прайм",
              "Без платной подписки": "Без платной подписки",
              ...(value.query &&
              !["Без платной подписки", "СберБизнес Прайм"].includes(
                value.query,
              )
                ? { [value.query]: "Фраза · " + value.query }
                : {}),
            }}
            onChange={(query) => set({ query })}
          />
          <small>
            Радар проверит минимальную сумму овернайта на сайте Сбера. Выбранная
            группа определяет, о каких изменениях придёт уведомление.
          </small>
        </div>
      )}
      {value.edition && (
        <EditionFields
          edition={value.edition}
          options={editions}
          names={bankNames}
          error={editionProblem}
          change={(edition) => {
            set({
              edition,
              banks: [edition.bank],
              ...(value.title === editionLabel(value.edition)
                ? { title: editionLabel(edition) }
                : {}),
              ...(value.goal === editionGoal(value.edition)
                ? { goal: editionGoal(edition) }
                : {}),
            });
          }}
        />
      )}
      {unclearCondition && (
        <div className="rsNote">
          <p role="status">
            Проверьте условие. Для ставки или места в рейтинге укажите один банк
            и один порог. Для комиссии РКО выберите услугу и порог.
          </p>
          <label className="taskSwitch">
            <input
              type="checkbox"
              checked={!needsReview}
              onChange={(e) => accept(e.target.checked ? value.goal : null)}
            />
            Сообщать о любом изменении материалов
          </label>
        </div>
      )}
      <fieldset className="taskBlock">
        <legend>
          <CalendarClock size={18} /> Когда запускать
        </legend>
        <div className="taskMode">
          {Object.entries(modes).map(([k, v]) => (
            <button
              type="button"
              key={k}
              aria-pressed={w.kind === k}
              onClick={() => kind(k)}
            >
              {v}
            </button>
          ))}
        </div>
        {recurring && (
          <div className="taskDays">
            {days.map((day, i) => (
              <button
                type="button"
                key={day}
                aria-pressed={w.days.includes(i)}
                onClick={() =>
                  timing({
                    days: w.days.includes(i)
                      ? w.days.filter((x) => x !== i)
                      : [...w.days, i].sort(),
                  })
                }
              >
                {day}
              </button>
            ))}
          </div>
        )}
        <div className="taskFields">
          {w.kind === "once" && (
            <label>
              Дата запуска
              <input
                type="date"
                value={w.day || ""}
                onChange={(e) => timing({ day: e.target.value || null })}
              />
              <small>
                Пустая дата означает запуск сразу после подтверждения.
              </small>
            </label>
          )}
          {(recurring || w.day) && (
            <label>
              Время запуска
              <input
                type="time"
                value={w.clock}
                required
                onChange={(e) => timing({ clock: e.target.value })}
              />
            </label>
          )}
          {w.kind === "event" && (
            <Menu
              label="Проверять"
              value={w.interval}
              onChange={(n) => timing({ interval: Number(n) })}
              choices={{
                15: "Каждые 15 минут",
                30: "Каждые 30 минут",
                60: "Каждый час",
                180: "Каждые 3 часа",
                360: "Каждые 6 часов",
                720: "Дважды в сутки",
                1440: "Раз в сутки",
              }}
            />
          )}
          <Menu
            label="Часовой пояс"
            choices={Object.fromEntries(
              zones.map((z, i) => [z, localNames[i]]),
            )}
            value={w.zone}
            onChange={(zone) => timing({ zone })}
          />
          <Menu
            label="Уведомлять в Радаре"
            value={noticeOf(value)}
            choices={
              w.kind === "once"
                ? { always: notices.always, silent: notices.silent }
                : notices
            }
            onChange={(policy) =>
              set({
                notify: policy === "condition" ? "auto" : policy,
                condition:
                  policy === "condition"
                    ? { kind: "changed", threshold: "3", bank: null }
                    : null,
              })
            }
          />
          {c && !value.edition && (
            <>
              <Menu
                label="Условие"
                choices={conditions}
                value={c.kind}
                onChange={(kind) => {
                  const metric = metricOf(kind);
                  const charge = kind.startsWith("fee_");
                  const sameUnit =
                    (rateOf(c.kind) && rateOf(kind)) ||
                    (rankOf(c.kind) && rankOf(kind)) ||
                    (c.fee && charge);
                  const target = targets[c.bank]
                    ? c.bank
                    : value.banks.length === 1
                      ? value.banks[0]
                      : null;
                  accept(null);
                  event({
                    kind,
                    bank: metric ? target : null,
                    fee: charge ? c.fee || { service: "", plan: "" } : null,
                    threshold: sameUnit
                      ? c.threshold
                      : charge || rateOf(kind)
                        ? ""
                        : "3",
                  });
                }}
              />
              {c.fee && (
                <>
                  <Menu
                    label="Услуга РКО"
                    choices={{
                      "": "Выберите услугу",
                      ...Object.fromEntries(
                        Object.entries(fees).map(([k, [name]]) => [k, name]),
                      ),
                    }}
                    value={c.fee.service}
                    required
                    onChange={(service) =>
                      event({
                        fee: { service, plan: c.fee.plan || "" },
                        threshold:
                          fees[service]?.[1] === unit ? c.threshold : "",
                      })
                    }
                  />
                  <label>
                    Порог комиссии{unit && ", " + unit}
                    <input
                      type="number"
                      min={0}
                      max={unit === "%" ? 100 : 999999.99}
                      step={unit === "%" ? "0.0001" : "0.01"}
                      value={c.threshold}
                      disabled={!unit}
                      required
                      onChange={(e) => event({ threshold: e.target.value })}
                    />
                  </label>
                  <label>
                    Тарифный пакет
                    <input
                      type="text"
                      placeholder="Все пакеты"
                      maxLength={150}
                      value={c.fee.plan || ""}
                      onChange={(e) =>
                        event({ fee: { ...c.fee, plan: e.target.value } })
                      }
                    />
                    <small>
                      Для одного пакета укажите его точное название.
                    </small>
                  </label>
                  {c.fee.service === "person" && (
                    <>
                      <label className="taskSwitch taskWide">
                        <input
                          type="checkbox"
                          checked={marginal}
                          onChange={(e) =>
                            event({
                              fee: e.target.checked
                                ? { ...c.fee, monthly_rub: "" }
                                : {
                                    service: c.fee.service,
                                    plan: c.fee.plan || "",
                                  },
                            })
                          }
                        />
                        Следить за ставкой в диапазоне
                      </label>
                      {marginal && (
                        <>
                          <label className="taskWide">
                            Переводы за месяц, ₽
                            <input
                              type="text"
                              inputMode="numeric"
                              maxLength={20}
                              placeholder="800 000"
                              value={c.fee.monthly_rub}
                              required
                              aria-invalid={!!volumeProblem}
                              aria-describedby="feeVolumeHelp"
                              onChange={(e) =>
                                event({
                                  fee: {
                                    ...c.fee,
                                    monthly_rub: e.target.value,
                                  },
                                })
                              }
                            />
                          </label>
                          <small id="feeVolumeHelp" className="taskWide">
                            Сверим ставку для части суммы в выбранном диапазоне.
                            Итоговая комиссия зависит от предыдущих переводов.
                            Сейчас доступны подтверждённые шкалы
                            Райффайзенбанка.
                          </small>
                          {volumeProblem && (
                            <p className="rsError taskWide" role="alert">
                              {volumeProblem}
                            </p>
                          )}
                        </>
                      )}
                    </>
                  )}
                  <small className="taskWide">
                    Сравним подтверждённые комиссии отдельно по банку, пакету,
                    региону и сегменту. Для пакетов сравним указанную банком
                    цену при тех же условиях. Личные скидки не рассчитываем.
                    Первое наблюдение задаёт точку отсчёта. Уведомление придёт
                    при пересечении порога.
                  </small>
                  {wrongFeeProduct && (
                    <p role="alert" className="rsError taskWide">
                      В разделе «Что сравнивать» выберите только РКО и отключите
                      расчёт индекса.
                    </p>
                  )}
                </>
              )}
              {metricOf(c.kind) && (
                <>
                  <Menu
                    label="Наблюдаемый банк"
                    choices={{ "": "Выберите банк", ...targets }}
                    required
                    value={targets[c.bank] ? c.bank : ""}
                    onChange={(bank) => event({ bank })}
                  />
                  <label>
                    {rankOf(c.kind) ? "Граница топа" : "Порог ставки, %"}
                    <input
                      type="number"
                      min={rankOf(c.kind) ? 1 : 0}
                      max={rankOf(c.kind) ? 19 : 10000}
                      step={rankOf(c.kind) ? 1 : "0.0001"}
                      value={c.threshold}
                      required
                      onChange={(e) => event({ threshold: e.target.value })}
                    />
                  </label>
                  {watchError ? (
                    <p className="rsError taskWide" role="alert">
                      {watchError}
                    </p>
                  ) : (
                    <small className="taskWide">
                      {rankOf(c.kind)
                        ? (value.portfolio
                            ? "Рейтинг по расходам на РКО. "
                            : "Рейтинг по доходу. ") +
                          "Место сравним только при полном составе группы. "
                        : "Сравним лучшую подтверждённую ставку банка. "}
                      Первое наблюдение задаёт точку отсчёта. Уведомление придёт
                      только при переходе через указанную границу.
                    </small>
                  )}
                </>
              )}
            </>
          )}
          {!value.edition &&
            (browser || value.page || c?.kind.startsWith("page_")) && (
              <label className="taskWide">
                Открытая страница для анализа
                <input
                  type="url"
                  inputMode="url"
                  placeholder="https://example.org/business/"
                  maxLength={500}
                  required={c?.kind.startsWith("page_")}
                  value={value.page || ""}
                  onChange={(e) => set({ page: e.target.value })}
                />
                <small>
                  {browser
                    ? "Прямая ссылка HTTPS без параметров. Радар прочитает текст страницы после подтверждения. Уточнить фразу можно в источниках."
                    : "Для чтения внешней страницы нужен доступ к браузеру."}
                </small>
              </label>
            )}
        </div>
        {c && (
          <small>
            Первая проверка запоминает исходное состояние. Уведомление появится
            при выполнении условия. Пропуск данных не считается изменением.
          </small>
        )}
      </fieldset>
      {!value.edition && (
        <>
          <fieldset className="taskBlock">
            <legend>Что сравнивать</legend>
            <Checks
              label="Продукты"
              items={products}
              selected={value.products}
              change={(products) =>
                set({
                  products,
                  ...(products.length === 1 && products[0] === "rko"
                    ? {}
                    : { portfolio: null }),
                })
              }
            />
            {alternate.error && (
              <p className="rsError" role="alert">
                {alternate.error}
              </p>
            )}
            <Menu
              label="Группа сравнения"
              choices={{
                "":
                  filter && newsOnly(value)
                    ? "Выбрать вручную или все банки"
                    : "Выбрать вручную или из вопроса",
                ...(detached
                  ? { saved: value.group + " · сохранённый состав" }
                  : {}),
                ...Object.fromEntries(
                  groups.map((g) => [g.id, g.name + " · " + g.banks.length]),
                ),
              }}
              value={snapshot?.id || (detached ? "saved" : "")}
              onChange={(id) => {
                const next = groups.find((g) => g.id === id);
                set({ group: next?.name || "", banks: next?.banks || [] });
              }}
            />
            <details className="taskBankList">
              <summary>
                <span>
                  {value.banks.length
                    ? "Банки · " +
                      value.banks.map((k) => bankNames[k]).join(", ")
                    : rankOf(c?.kind) || c?.fee || (filter && newsOnly(value))
                      ? "Все банки"
                      : "Все банки или выбор из вопроса"}
                </span>
                <ChevronDown size={16} />
              </summary>
              <Checks
                label="Банки для сравнения"
                items={bankNames}
                selected={value.banks}
                change={(banks) => set({ banks, group: "" })}
              />
              <button
                type="button"
                className="link"
                onClick={() => set({ banks: [], group: "" })}
              >
                Сбросить выбор
              </button>
            </details>
            {filter ? (
              <fieldset className="taskBlock">
                <legend>Фильтры Market Watch</legend>
                <div className="taskFields">
                  <Menu
                    label="Тематика публикаций"
                    choices={newsTopics}
                    value={filter.topic}
                    onChange={(topic) =>
                      set({ newsFilter: { ...filter, topic } })
                    }
                  />
                  <label>
                    Фраза в ленте
                    <input
                      maxLength={160}
                      value={filter.phrase}
                      placeholder="Все публикации по теме"
                      onChange={(e) =>
                        set({
                          newsFilter: { ...filter, phrase: e.target.value },
                        })
                      }
                    />
                  </label>
                </div>
                <small>
                  В ленте учитываются выбранные банки и продукты. Без выбора
                  агент следит за всеми банками и направлениями. Он ищет фразу в
                  заголовке, описании, пояснении и названии источника без
                  ограничения по дате.
                </small>
                <button
                  type="button"
                  className="link"
                  onClick={() => set({ newsFilter: null })}
                >
                  Убрать фильтры Market Watch
                </button>
              </fieldset>
            ) : (
              readsNews && (
                <button
                  type="button"
                  className="link"
                  onClick={() =>
                    set({
                      newsFilter: { phrase: value.query || "", topic: "all" },
                    })
                  }
                >
                  Настроить фильтры Market Watch
                </button>
              )
            )}
            {placement && !sitesOnly(value) && !newsOnly(value) && (
              <div className="taskFields">
                <label>
                  {currency
                    ? value.products.length === 1
                      ? "Остаток на расчётном счёте"
                      : "Сумма размещения или начальный остаток"
                    : "Сумма размещения"}
                  <input
                    type="number"
                    required
                    min={zeroStart ? "0" : "0.01"}
                    step="0.01"
                    value={t.amount}
                    onChange={(e) => terms({ amount: e.target.value })}
                  />
                </label>
                <Menu
                  label="Валюта"
                  value={t.currency}
                  choices={{
                    RUB: "Рубли",
                    CNY: "Юани",
                    USD: "Доллары США",
                    EUR: "Евро",
                  }}
                  onChange={(currency) => terms({ currency })}
                />
                {value.products.some(
                  (x) => x !== "overnight" && x !== "rko",
                ) && (
                  <label>
                    Срок, дней
                    <input
                      type="number"
                      required
                      min={1}
                      max={730}
                      step={1}
                      value={t.days}
                      onChange={(e) => terms({ days: e.target.value })}
                    />
                  </label>
                )}
                {currency && (
                  <label>
                    В налоговую копилку, %
                    <input
                      type="number"
                      min="0.000001"
                      max={100}
                      required
                      step="0.000001"
                      value={t.share}
                      onChange={(e) => terms({ share: e.target.value })}
                    />
                  </label>
                )}
                <label>
                  Дата расчёта
                  <input
                    type="date"
                    value={t.start || ""}
                    onChange={(e) => terms({ start: e.target.value || null })}
                  />
                  <small>
                    По умолчанию день запуска. Для рейтинга нужна текущая дата.
                  </small>
                </label>
                <Menu
                  label="Тип клиента"
                  choices={{ ip: "ИП", company: "Компания" }}
                  value={t.eligible}
                  onChange={(eligible) => terms({ eligible })}
                />
              </div>
            )}
            {((currency && canCalculate) || !!t.tax_flows?.length) && (
              <TaskCashflow
                terms={t}
                enabled={currency && canCalculate}
                issue={movementIssue}
                change={(tax_flows) => terms({ tax_flows })}
              />
            )}
            {value.products.includes("overnight") &&
              !sitesOnly(value) &&
              !newsOnly(value) && (
                <small>Базовый срок овернайта всегда один день.</small>
              )}
            {value.portfolio && !value.portfolio.terms.region.trim() && (
              <p role="status">
                Укажите город или регион для индекса. Для общих условий введите
                «Россия».
              </p>
            )}
            {value.products.length === 1 && value.products[0] === "rko" && (
              <PortfolioInput
                portfolio={value.portfolio}
                set={(portfolio) =>
                  set({
                    portfolio,
                    area: portfolio?.terms.region || "",
                    segment: portfolio
                      ? portfolio.profile.startsWith("ip")
                        ? "ИП"
                        : "ЮЛ"
                      : "",
                  })
                }
              />
            )}
            {!value.portfolio &&
              (!placement || value.products.includes("rko")) && (
                <div className="taskFields">
                  <label>
                    Регион РКО
                    <input
                      placeholder="Все регионы"
                      maxLength={90}
                      value={value.area}
                      onChange={(e) => set({ area: e.target.value })}
                    />
                  </label>
                  <Menu
                    label="Сегмент РКО"
                    choices={{
                      "": "Из вопроса или все",
                      ИП: "ИП",
                      ЮЛ: "Юридические лица",
                    }}
                    value={value.segment}
                    onChange={(segment) => set({ segment })}
                  />
                </div>
              )}
            <Menu
              label="Формат результата"
              value={value.format}
              choices={formats}
              onChange={(format) => set({ format })}
            />
          </fieldset>
          <details
            className="taskMore"
            open={!!(seed.missingSkill || seed.missingConnector)}
          >
            <summary>
              <SlidersHorizontal size={16} /> Источники и инструменты{" "}
              <ChevronDown size={16} />
            </summary>
            <Checks
              label="Разрешить только выбранные источники"
              items={readers}
              selected={value.sources}
              change={(sources) => set({ sources })}
            />
            <small>
              Без выбора агент подберёт инструменты по цели. Условие может
              добавить проверку публикаций или расчёт накоплений.
            </small>
            {value.sources.includes("sites") && (
              <p className="rsNote">
                Агент сверит архив наблюдений за страницами банков. В поле ниже
                укажите пакет или услугу.
                {value.banks.includes("tochka") &&
                  value.products.includes("deposit") &&
                  " Для депозитов Точки можно указать название и срок, например «Универсальный+ на 30 дней»."}
                {value.banks.includes("ubrr") &&
                  value.products.includes("deposit") &&
                  " Для УБРиР введите сумму и срок, например «айДепозит 750 тыс. ₽ на 30 дней». На границе сумм отслеживаются оба соседних столбца."}{" "}
                Срок действия тарифа проверяйте в сборнике.
              </p>
            )}
            <div className="taskFields">
              {(!filter || !newsOnly(value)) && (
                <label>
                  {filter
                    ? "Фраза в документах и изменениях на сайтах"
                    : "Фраза в документах, публикациях и изменениях на сайтах"}
                  <input
                    maxLength={150}
                    placeholder="Например, налоговый резерв"
                    value={value.query}
                    onChange={(e) => set({ query: e.target.value })}
                  />
                </label>
              )}
              <label>
                Шагов на продукт
                <input
                  type="number"
                  min={1}
                  max={6}
                  required
                  value={value.steps}
                  onChange={(e) => set({ steps: e.target.value })}
                />
              </label>
              <Menu
                label="Навык команды"
                choices={{
                  "": "Без навыка",
                  ...Object.fromEntries(
                    list.skills
                      .filter(belongs)
                      .map((x) => [x.id, x.name + " · v" + x.edition]),
                  ),
                }}
                value={value.skill}
                onChange={(key) => {
                  const rule = list.skills.find((x) => x.id === key);
                  set({
                    skill: key || null,
                    ...(rule ? { banks: [rule.bank], group: "" } : {}),
                  });
                }}
              />
              <Menu
                label="Источник MCP"
                value={value.connector}
                choices={{
                  "": "Без источника",
                  ...Object.fromEntries(
                    list.connectors.filter(belongs).map((x) => [x.id, x.name]),
                  ),
                }}
                onChange={(key) =>
                  set({
                    connector: key || null,
                    requireConnector: !!key && value.requireConnector,
                  })
                }
              />
              {value.connector && (
                <label className="taskSwitch">
                  <input
                    type="checkbox"
                    checked={value.requireConnector}
                    onChange={(e) =>
                      set({ requireConnector: e.target.checked })
                    }
                  />{" "}
                  Остановить при недоступности MCP
                </label>
              )}
              {(browser || value.browser) && (
                <label className="taskSwitch">
                  <input
                    type="checkbox"
                    checked={value.browser}
                    onChange={(e) => set({ browser: e.target.checked })}
                  />{" "}
                  Искать сборник через Browser Use
                </label>
              )}
              {(models || value.model) && (
                <label className="taskSwitch">
                  <input
                    type="checkbox"
                    checked={value.model}
                    onChange={(e) => set({ model: e.target.checked })}
                  />{" "}
                  {models || "Модель отключена"}
                </label>
              )}
              {value.model && (
                <label>
                  Токенов на продукт
                  <input
                    type="number"
                    min={1}
                    max={100000}
                    required
                    value={value.tokens}
                    onChange={(e) => set({ tokens: e.target.value })}
                  />
                </label>
              )}
            </div>
            {(seed.missingSkill || seed.missingConnector) && (
              <p role="alert">
                Один из инструментов недоступен. Проверьте выбор перед
                сохранением.
              </p>
            )}
          </details>
        </>
      )}
      {value.steps < min && (
        <p className="rsError" role="alert">
          Для всех выбранных источников может потребоваться больше шагов.
          Проверьте лимит.
        </p>
      )}
      <footer>
        <small>
          {ownership[owner]} · {modes[w.kind]} · {formats[value.format]}
          {value.model
            ? " · до " +
              (
                value.tokens * Math.max(1, value.products.length)
              ).toLocaleString("ru-RU") +
              " токенов"
            : ""}
        </small>
        <div className="taskButtons">
          <Btn
            type="submit"
            value="draft"
            disabled={
              busy ||
              voice ||
              wrongFeeProduct ||
              !!watchError ||
              !!movementIssue
            }
            view="outlined"
            icon={Save}
          >
            Сохранить черновик
          </Btn>
          <Btn
            type="submit"
            value="confirm"
            disabled={
              busy ||
              voice ||
              wrongFeeProduct ||
              !!watchError ||
              !!movementIssue ||
              needsReview
            }
            view="primary"
            icon={Play}
          >
            {w.kind === "once" && !w.day
              ? "Подтвердить и запустить"
              : "Подтвердить расписание"}
          </Btn>
        </div>
      </footer>
    </form>
  );
}
