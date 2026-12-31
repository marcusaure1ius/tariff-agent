import { lastCalculation, rememberCalculation } from "./MatrixCosts";
import React, { useState, useEffect } from "react";
import { ChevronDown, ArrowUpRight, RefreshCw } from "lucide-react";
import { api, useApp, Btn, dayLabel } from "./ui";
import { GroupPicker, useGroup, groupLink } from "./ComparisonGroups";
import {
  baseTerms,
  Customer,
  ProfileSelect,
  RegionField,
  BundleFields,
  ModeSwitch,
  useCatalogue,
} from "./PortfolioFields";
import { CostHistory, diff, number, rub } from "./CostHistory";
import { Benchmarks, BankTable, CostDetail } from "./CostDetail";

function Preview({ inputs: p }) {
  return (
    <div className="ixInputs">
      {[
        [
          p.segment === "ИП" ? "Поступления ИП" : "Поступления ЮЛ",
          rub(p.income),
        ],
        ["Платежи ЮЛ", number(p.payments)],
        ...(p.segment === "ИП" ? [["ИП себе", rub(p.own)]] : []),
        ["Другим физлицам", rub(p.person)],
        ["Снятие", rub(p.cash)],
      ].map(([k, v]) => (
        <span key={k}>
          {k} <b>{v}</b>
        </span>
      ))}
    </div>
  );
}

function Explain({ data: d, pick }) {
  const { bankName } = useApp();
  const p = d.selected,
    moves = d.changes.filter((e) => e.day <= p.day);
  const joins = p.joined.map(bankName),
    losses = p.left.map(bankName);
  return (
    <section className="ixExplain">
      <h3>Что повлияло на результат</h3>
      {d.notes.map((line, i) => (
        <p key={i}>{line}</p>
      ))}
      {joins.length > 0 && <p>Появилась цена · {joins.join(", ")}</p>}
      {losses.length > 0 && <p>Пропала цена · {losses.join(", ")}</p>}
      {p.day !== d.query.start && p.market.components.length === 1 && (
        <p>
          Стоимость в начале периода · {rub(p.market.start)}. На выбранную дату
          · {rub(p.market.end)}.
        </p>
      )}
      {p.day !== d.query.start && p.market.components.length > 1 && (
        <p>
          Общие конкуренты на обе даты ·{" "}
          {p.market.components.map(bankName).join(", ")}.{" "}
          {p.market.start === p.market.end
            ? "Медиана на обе даты · " + rub(p.market.start) + "."
            : "Медиана изменилась с " +
              rub(p.market.start) +
              " до " +
              rub(p.market.end) +
              "."}
        </p>
      )}
      {p.count > 1 && !!p.leaders.length && (
        <p>
          Минимальная стоимость у конкурентов ·{" "}
          {p.leaders.map(bankName).join(", ")} · {rub(p.benchmarks.best.value)}
          {p.benchmarks.best.delta != null && (
            <>
              . Разница с Альфой (Альфа − минимум){" "}
              {diff(p.benchmarks.best.delta)}
              {p.benchmarks.best.percent != null
                ? " (" + number(p.benchmarks.best.percent) + " %)"
                : ""}
              .
            </>
          )}
        </p>
      )}
      {moves.length > 0 && (
        <details>
          <summary>Переходы и изменения · {moves.length}</summary>
          <div className="ixMoves">
            {moves.toReversed().map((m) => (
              <div key={m.day + m.bank}>
                <button
                  type="button"
                  className="link"
                  onClick={() => pick(m.day, m.bank)}
                >
                  {dayLabel(m.day)} · {bankName(m.bank)} · {diff(m.delta)}
                </button>
                <p>
                  {m.old}
                  {m.switched ? " → " + m.new : ""}
                </p>
                {m.switched && (
                  <p>
                    {m.switching === null
                      ? "Предыдущий пакет недоступен. Разделить влияние цены и смены пакета нельзя."
                      : "Изменение прежнего тарифа " +
                        diff(m.repricing) +
                        ", смена сочетания " +
                        diff(m.switching) +
                        "."}
                  </p>
                )}
                <small>
                  {Object.entries(m.services)
                    .map(([k, v]) => d.labels[k] + " " + diff(v))
                    .join(" · ")}
                </small>
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  );
}

function Analysis({ catalogue: c, reload }) {
  const groups = useGroup();
  const { initialBank } = useApp();
  const [focus, choose] = useState(initialBank || "alfa");
  const [target, compare] = useState("median");
  const [previous] = useState(lastCalculation);
  const [profile, portrait] = useState(previous?.profile || "ip0");
  const [terms, configure] = useState(previous?.terms || { ...baseTerms });
  const [mode, setMode] = useState(previous?.mode || "best");
  const [saved, lock] = useState(previous?.fixed || {});
  const [period, setPeriod] = useState(() => {
    if (previous)
      return { start: previous.start, end: previous.end, on: previous.on };
    const first = c.days.find(
      (t) =>
        t <= c.today && Date.parse(c.today) - Date.parse(t) <= 29 * 86400000,
    );
    return { start: first || c.today, end: c.today, on: null };
  });
  const [response, save] = useState(null);
  const [retry, repeat] = useState(0);
  const { start, end, on } = period;
  const banks = groups.group?.banks || [];
  const bank = banks.includes(focus) ? focus : "alfa";
  const benchmark =
    banks.includes(target) || ["mean", "median", "best"].includes(target)
      ? target
      : "median";
  const fixed = Object.fromEntries(
    Object.entries(saved).filter(([k]) => banks.includes(k)),
  );
  const input = JSON.stringify({
    profile,
    mode,
    terms,
    fixed,
    start,
    end,
    on,
    banks,
    group: groups.group?.name || "",
  });
  const issue =
    !start || !end
      ? "Укажите обе даты."
      : start > end
        ? "Начало периода позже окончания."
        : Date.parse(end) - Date.parse(start) > 365 * 86400000
          ? "Доступно до 366 календарных дней."
          : end > c.today
            ? "Выберите период наблюдений по сегодняшний день."
            : terms.region.trim().length < 2
              ? "Укажите регион."
              : "";
  const ready = !!groups.group && !issue;
  const request = ready ? input : "";
  const scope = groups.team + "|" + groups.key + "|" + retry;
  useEffect(() => {
    if (!request) return;
    const abort = new AbortController();
    const handle = setTimeout(() => {
      api("indices", JSON.parse(request), abort.signal)
        .then((data) => {
          if (!abort.signal.aborted) save({ data, request, scope });
        })
        .catch((e) => {
          if (!abort.signal.aborted) save({ error: e.message, request, scope });
        });
    }, 170);
    return () => {
      clearTimeout(handle);
      abort.abort();
    };
  }, [request, scope]);
  const active =
    request && response?.request === request && response?.scope === scope
      ? response
      : null;
  const error = issue || active?.error;
  const d = active?.data;
  const query = (k) => setPeriod({ ...period, ...k, on: null });
  const change = (patch) => configure({ ...terms, ...patch });
  const pick = (day, b) => {
    setPeriod({ ...period, on: day });
    if (b) choose(b);
  };
  return (
    <div className="ixDesk">
      <section className="card ixControl">
        <div className="ixRow">
          <h2>Стоимость месяца РКО</h2>
          <ModeSwitch value={mode} change={setMode} />
          <button
            className="ixRefresh"
            type="button"
            onClick={() => {
              reload();
              repeat(retry + 1);
            }}
            aria-label="Обновить наблюдения"
          >
            <RefreshCw size={18} />
            Обновить
          </button>
        </div>
        <p className="ixMuted">
          {mode === "best"
            ? "На каждую дату выбираем пакет с минимальной суммой по всем операциям портрета."
            : "Закрепляем пакет и подписки на начало периода. Для каждого банка их можно изменить в разбивке."}
        </p>
        <div className="ixRow">
          <ProfileSelect
            catalogue={c}
            profile={profile}
            change={(k) => {
              portrait(k);
              lock({});
            }}
          />
          <RegionField catalogue={c} terms={terms} change={change} />
          <Customer terms={terms} change={change} />
          <label className="ixField">
            Начало периода
            <input
              type="date"
              aria-label="Начало периода"
              value={start}
              max={c.today}
              onChange={(e) => query({ start: e.target.value })}
            />
          </label>
          <label className="ixField">
            Конец периода
            <input
              type="date"
              aria-label="Конец периода"
              value={end}
              max={c.today}
              onChange={(e) => query({ end: e.target.value })}
            />
          </label>
        </div>
        <Preview inputs={c.presets.find((r) => r.id === profile).profile} />
        <GroupPicker directory={groups} edit />
        <BundleFields terms={terms} change={change} />
      </section>
      {error ? (
        <div role="alert" className="card ixError">
          {error}{" "}
          {active?.error && (
            <button
              className="link"
              type="button"
              onClick={() => repeat(retry + 1)}
            >
              Повторить
            </button>
          )}
        </div>
      ) : !d ? (
        (ready || groups.loading) && (
          <p role="status" className="ixMuted">
            Проверяю предложения и даты…
          </p>
        )
      ) : (
        <>
          <section className="card ixResults">
            <div className="ixRow">
              <h2>{dayLabel(d.selected.day)}</h2>
              <small>
                {d.query.group} · {Object.keys(d.selected.values).length} из{" "}
                {d.members.length} банков с сопоставимой ценой
              </small>
              <a
                href={groupLink("matrix", groups)}
                onClick={() => rememberCalculation(groups, d.query)}
                className="ixTo"
              >
                Ставки в матрице <ArrowUpRight size={16} />
              </a>
            </div>
            {d.preview === d.selected.day && (
              <p className="ixWarning">
                За сегодня ещё нет сохранённой точки. Сейчас показан расчёт по
                доступным документам.
              </p>
            )}
            <Benchmarks
              point={d.selected}
              initial={d.selected.day === d.query.start}
              benchmark={benchmark}
              setBenchmark={compare}
              group={d.members}
            />
            <div className="ixColumns">
              <CostHistory
                data={d}
                bank={bank}
                pickBank={choose}
                benchmark={benchmark}
                pick={pick}
              />
              <Explain data={d} pick={pick} />
            </div>
          </section>
          <div className="card ixColumns ixPrices">
            <BankTable data={d} bank={bank} change={choose} />
            <CostDetail
              key={bank + "-" + d.selected.day}
              data={d}
              bank={bank}
              update={lock}
            />
          </div>
          <details className="card ixMethod">
            <summary>
              <ChevronDown size={17} />
              Как читать показатели
            </summary>
            <p>
              Стоимость месяца включает обслуживание, переводы, зачисления,
              снятие, платежи и выбранные опции. К выбору допускаются только
              проверенные сочетания с источником, регионом и подтверждённым
              сроком действия. Устаревшие значения и неполные суммы исключены из
              рейтинга. Для ВТБ регион сравнения совпадает с адресом
              регистрации. Сравниваем полный месяц с одной физической
              универсальной картой без льготы при действующем договоре.
            </p>
            <p>
              Индекс равен 100 на начало периода с ненулевой ценой. Цена
              выбранного дня делится на цену начала и умножается на 100. При
              нулевой базе видно изменение в рублях. Для общего рынка в обе даты
              используем медиану одного и того же набора конкурентов.
            </p>
            <p>
              Альфа участвует в рейтинге. Разница в этом разделе равна цене
              Альфы за вычетом ориентира. Отрицательная разница означает
              экономию. Среднее, медиана и лучшая цена берутся по одному
              предложению каждого конкурента. Равные цены делят место. Прочерк
              означает недостаток данных.
            </p>
            <p>
              Дата наблюдения показывает время проверки. Дата вступления в силу
              указана в сборнике. В истории остаётся последняя сохранённая точка
              за день по Москве.
            </p>
          </details>
        </>
      )}
    </div>
  );
}

export default function Indices() {
  const { catalogue, reload } = useCatalogue();
  if (catalogue?.error)
    return (
      <div className="card ixError" role="alert">
        {catalogue.error}{" "}
        <Btn view="outlined" onClick={reload}>
          Повторить
        </Btn>
      </div>
    );
  return catalogue ? (
    <Analysis catalogue={catalogue} reload={reload} />
  ) : (
    <div role="status">Загружаю историю РКО…</div>
  );
}
