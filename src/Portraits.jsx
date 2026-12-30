import { settingsStore } from "./ui";
import React, { useEffect, useState } from "react";
import {
  Radar,
  ArrowRight,
  MessageSquareText,
  FlaskConical,
  Plus,
  ChevronDown,
} from "lucide-react";
import { Input } from "@alfalab/core-components-input";
import { api, Btn, useApp, Logo, money, Select, External } from "./ui";
import { Details, preferenceKey, useLoad } from "./Insights";
import {
  available,
  cause,
  cent,
  choices,
  comparable,
  compare,
  fit,
  label,
  minimum,
  titleFor,
  pricingVersion,
} from "./portraitModel";
import { Advice, useAdvice } from "./PortraitAdvice";
import { PriceSources } from "./PriceSources";
import { Simulation, Timeline } from "./PortraitLab";

const bands = {
  "": "Вся выручка",
  "0–10": "0–10 млн ₽",
  "10–120": "10–120 млн ₽",
  "120–500": "120–500 млн ₽",
};
const accessOptions = {
  "": "Все клиенты",
  new: "Новые клиенты",
  existing: "Действующие клиенты",
};
const modes = { [fit]: fit, [minimum]: "По цене" };
const focusDetails = () =>
  requestAnimationFrame(() =>
    document.querySelector(".pairPanel")?.scrollIntoView({ block: "start" }),
  );
function Summary({ results, onPick, mode, data, query, simulate }) {
  const { labels } = data;
  const { rows, error } = useAdvice(query, data);
  const { bankName, show } = useApp();
  const [more, setMore] = useState(false);
  const covered = results.filter((r) => r.rank);
  const leads = covered.filter((r) => r.gap < 0).length;
  const ties = covered.filter((r) => r.gap === 0).length;
  const picks = covered.sort((a, b) => b.gap - a.gap);
  if (!picks.length) return null;
  return (
    <aside
      className="card marketBrief portraitBrief"
      aria-label="Выводы агента"
    >
      <div className="briefHeader">
        <Radar size={19} />
        <h2>
          Альфа дешевле · {leads} из {covered.length}
          {ties > 0 && " · наравне " + ties}
        </h2>
        {picks.length > 1 && (
          <button aria-expanded={more} onClick={() => setMore(!more)}>
            {more ? "Свернуть" : "Ещё " + (picks.length - 1)}
            <ChevronDown size={16} />
          </button>
        )}
      </div>
      {picks.slice(0, more ? picks.length : 1).map(({ p, best, alfa, gap }) => (
        <div key={p.id} className="briefStory">
          <div>
            <div className="briefMeta">
              <Logo bank={best.bank} />
              {bankName(best.bank)} · {titleFor(p)}
            </div>
            <h3>
              {gap === 0
                ? "Стоимость совпадает"
                : "Альфа " +
                  (gap > 0 ? "дороже" : "дешевле") +
                  " на " +
                  money(Math.abs(gap)) +
                  " в месяц"}
            </h3>
            <p>
              {money(alfa.total)} в Альфе и {money(best.total)} у конкурента ·{" "}
              {mode === "fixed"
                ? "выбранные пакеты"
                : modes[mode].toLowerCase()}
            </p>
            <p>{cause(alfa, best, labels)}</p>
          </div>
          <div className="briefNext">
            <Advice
              insight={rows?.[p.id]}
              error={error}
              alfa={alfa}
              best={best}
              labels={labels}
              details
              simulate={(h) => simulate(p, alfa, best, h)}
            />
            <div>
              <button onClick={() => onPick(p, best.bank)}>
                Разобрать расчёт <ArrowRight size={15} />
              </button>
              <button
                onClick={() =>
                  show({
                    type: "ask",
                    question:
                      "Сравни пакеты «" +
                      label(alfa) +
                      "» Альфа-Банка и «" +
                      label(best) +
                      "» (" +
                      bankName(best.bank) +
                      ") для " +
                      p.profile.segment +
                      ". Поступления " +
                      p.profile.income +
                      " ₽, платежей юрлицам " +
                      p.profile.payments +
                      ", себе " +
                      p.profile.own +
                      " ₽, другим физлицам " +
                      p.profile.person +
                      " ₽, снятие " +
                      p.profile.cash +
                      " ₽. Переводов себе " +
                      p.profile.own_count +
                      ", другим физлицам " +
                      p.profile.person_count +
                      ". Снятие " +
                      (p.profile.cash_first ? "до" : "после") +
                      " переводов другим физлицам. В расчёте портрета " +
                      money(alfa.total) +
                      " и " +
                      money(best.total) +
                      ". " +
                      cause(alfa, best, labels) +
                      " Какие комиссии дают разницу и что можно изменить в пакете Альфы? Проверь результат в симуляторе и укажи источники.",
                  })
                }
              >
                <MessageSquareText size={15} />
                Спросить агента
              </button>
            </div>
          </div>
        </div>
      ))}
    </aside>
  );
}

function SaveForm({ profile, onSaved, close }) {
  const [name, setName] = useState(""),
    [band, setBand] = useState(""),
    [err, fail] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <form
      className="card savePortrait"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          const item = await api("profiles/save", { name, profile, band });
          onSaved(item);
        } catch (e) {
          fail(e.message);
          setBusy(false);
        }
      }}
    >
      <h2>Новый портрет · {profile.segment}</h2>
      <p className="productHint">
        Поступления {money(profile.income)}, платежей ЮЛ — {profile.payments},
        себе {money(profile.own)}, другим физлицам {money(profile.person)},
        снятие {money(profile.cash)}. Портрет попадёт в ежедневный мониторинг.
      </p>
      <div className="pControls">
        <Input
          block
          autoFocus
          size={40}
          placeholder="Название портрета"
          value={name}
          maxLength={64}
          onChange={(e) => setName(e.target.value)}
        />
        <Select
          label="Выручка нового портрета"
          options={{ ...bands, "": "Выручка не указана" }}
          value={band}
          onChange={setBand}
        />
        <Btn view="primary" type="submit" disabled={!name.trim() || busy}>
          Сохранить
        </Btn>
        <Btn type="button" onClick={close}>
          Отмена
        </Btn>
      </div>
      {err && <p role="alert">{err}</p>}
    </form>
  );
}

function Matrix({ results, banks, current, choose, view, vtb }) {
  const { bankName } = useApp();
  return (
    <div className="scroll portraitScroll">
      <table
        className={
          "profileTable portraitGrid" + (banks.length >= 7 ? " wideBanks" : "")
        }
      >
        <thead>
          <tr>
            <th>
              Портрет клиента<small>Выручка за год</small>
            </th>
            {banks.map((k) => (
              <th key={k} title={bankName(k)}>
                <span>
                  <Logo bank={k} />
                  {k === "raif" && banks.length >= 7
                    ? "Райффайзен"
                    : bankName(k)}
                </span>
              </th>
            ))}
            <th>
              Место Альфы<small>К лучшему конкуренту</small>
            </th>
          </tr>
        </thead>
        <tbody>
          {results.map(({ p, alfa, offers, gap, count, rank }) => (
            <tr
              key={p.id}
              className={p.id === current.id ? "picked" : ""}
              onClick={() => choose(p)}
            >
              <td>
                <button
                  aria-pressed={p.id === current.id}
                  onClick={(e) => {
                    e.stopPropagation();
                    choose(p, null, true);
                  }}
                >
                  {p.name ||
                    money(p.profile.income) +
                      " · " +
                      p.profile.payments +
                      " плат."}
                  <small>
                    {p.band ? bands[p.band] : "Выручка не указана"}
                    {p.share
                      ? " · " +
                        (p.share === 80 ? "основной" : "редкий") +
                        " (" +
                        p.share +
                        "%)"
                      : ""}
                  </small>
                </button>
              </td>
              {banks.map((k) => {
                const r = offers[k];
                const diff =
                  comparable(alfa) && comparable(r)
                    ? cent(r.total - alfa.total)
                    : null;
                const reason =
                  k === "vtb" && (vtb?.note || vtb?.missing?.[p.id]);
                if (!r && reason)
                  return (
                    <td key={k} data-title={bankName(k)}>
                      <details
                        className="portraitGap"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <summary>Нет расчёта</summary>
                        <small>
                          {reason}{" "}
                          {vtb?.document && (
                            <External href={vtb.document.url}>
                              Сборник ВТБ
                            </External>
                          )}
                        </small>
                      </details>
                    </td>
                  );
                if (!r)
                  return (
                    <td
                      key={k}
                      data-title={bankName(k)}
                      title="Нет полного расчёта для выбранных условий"
                    >
                      —
                    </td>
                  );
                const delta =
                  diff == null || k === "alfa"
                    ? null
                    : diff === 0
                      ? "Как в Альфе"
                      : (diff > 0 ? "+" : "−") +
                        (view === "percent" && Number(alfa.total)
                          ? (
                              (Math.abs(diff) * 100) /
                              alfa.total
                            ).toLocaleString("ru-RU", {
                              maximumFractionDigits: 1,
                            }) + "%"
                          : money(Math.abs(diff)));
                return (
                  <td key={k} data-title={bankName(k)}>
                    <button
                      title={
                        label(r) +
                        " · " +
                        money(r.total) +
                        (diff != null && k !== "alfa"
                          ? " · к Альфе " + money(diff)
                          : "")
                      }
                      onClick={(e) => {
                        e.stopPropagation();
                        choose(p, k, true);
                      }}
                    >
                      <b>
                        {r.estimate && view !== "cost"
                          ? "—"
                          : view === "cost" || !delta
                            ? money(r.total)
                            : delta}
                      </b>
                      <small>
                        {label(r)}
                        {r.estimate && <small>Оценка вне рейтинга</small>}
                      </small>
                    </button>
                  </td>
                );
              })}
              <td data-title="Место Альфы">
                {rank ? (
                  <>
                    <b className={gap > 0 ? "pLoss" : "pWin"}>
                      {rank} из {count}
                    </b>
                    <small>
                      {gap === 0
                        ? "Поровну"
                        : (gap > 0 ? "Дороже на " : "Дешевле на ") +
                          money(Math.abs(gap))}
                    </small>
                  </>
                ) : (
                  "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!results.length && (
        <p className="productHint">Нет портретов с такими параметрами.</p>
      )}
    </div>
  );
}

export function Profiles() {
  const { db, bankName, initialBank, go } = useApp();
  const [version, refresh] = useState(0);
  const [data, error] = useLoad(
    "profiles",
    [db.digest.created, version, pricingVersion(db)].join(","),
  );
  const [prefs] = useState(() =>
    JSON.parse(settingsStore.getItem(preferenceKey) || "{}"),
  );
  const [segment, setSegment] = useState(prefs.segment || "ИП"),
    [tab, setTab] = useState("matrix");
  const [seed, setSeed] = useState(null);
  const [id, setId] = useState(prefs.profileId || "");
  const [mode, setMode] = useState(
    prefs.mode || (prefs.base === minimum ? minimum : fit),
  );
  const [base, setBase] = useState(prefs.base || mode);
  const [bank, setBank] = useState(initialBank || prefs.bank || "tochka");
  const [rival, setRival] = useState(initialBank ? mode : prefs.rival || mode);
  const [access, setAccess] = useState(prefs.access || ""),
    [band, setBand] = useState(prefs.band || "");
  const [view, setView] = useState("cost"),
    [scope, setScope] = useState(""),
    [mine, setMine] = useState(false),
    [saving, save] = useState(null);
  useEffect(() => {
    settingsStore.setItem(
      preferenceKey,
      JSON.stringify({
        segment,
        profileId: id,
        base,
        rival,
        mode,
        bank,
        access,
        band,
      }),
    );
  }, [segment, id, base, rival, mode, bank, access, band]);
  useEffect(() => {
    const saved = data?.presets.find((p) => p.id === id);
    if (saved && saved.profile.segment !== segment)
      setSegment(saved.profile.segment);
  }, [data, id]);
  if (!data)
    return <section className="card">{error || "Загружаем портреты…"}</section>;
  const incomplete = data.prices.find(
    (r) =>
      r.missingFee && (!access || r.access === access || r.access === "all"),
  );
  const quotes = data.prices.filter((r) => available(r, access));
  const active = Object.keys(db.banks).filter((k) =>
    quotes.some((r) => r.bank === k),
  );
  const competitors = active.filter((k) => k !== "alfa");
  const selectedBank = competitors.includes(bank) ? bank : competitors[0];
  const all = ["alfa", ...competitors];
  const historicBanks = new Set(
    Object.values(data.days).flatMap((d) =>
      Object.keys(d).map((key) => key.split("|")[1]),
    ),
  );
  const historical = Object.keys(db.banks).filter(
    (k) =>
      historicBanks.has(k) || quotes.some((r) => r.bank === k && comparable(r)),
  );
  const items = data.presets.filter(
    (x) =>
      x.profile.segment === segment &&
      (!band || band === x.band) &&
      (!mine || x.name),
  );
  const current = items.find((p) => p.id === id) || items[0];
  const vtbGap = data.vtb?.missing?.[current?.id];
  const plans = (k) => choices(quotes.filter((r) => r.bank === k).map(label));
  const a = plans("alfa")[base] ? base : mode,
    b = plans(selectedBank)[rival] ? rival : mode;
  const banks =
    scope === "all"
      ? Object.keys(db.banks)
      : scope === "pair"
        ? ["alfa", selectedBank].filter(Boolean)
        : all;
  const results = items.map((p) =>
    compare(p, quotes, banks, access, mode, { alfa: a, [selectedBank]: b }),
  );
  const sberEstimate =
    results.find((r) => r.offers.sber?.estimate && r.p.id === current?.id) ||
    results.find((r) => r.offers.sber?.estimate);
  const choose = (p, k, scroll = false) => {
    setId(p.id);
    save(null);
    if (k && k !== "alfa" && k !== selectedBank) {
      setBank(k);
      setRival(mode);
    }
    if (scroll) focusDetails();
  };
  const changeMode = (v) => {
    setMode(v);
    setBase(v);
    setRival(v);
  };
  const fixed = a !== mode || b !== mode;
  const strategy = (v) => (v === fit ? "fit" : v === minimum ? "price" : v);
  const query =
    mode === fit && !fixed && !access && scope !== "pair"
      ? null
      : {
          access,
          mode: strategy(mode),
          bank: scope === "pair" ? selectedBank : "",
          fixed: { alfa: strategy(a), [selectedBank]: strategy(b) },
        };
  const simulate = (p, alfa, best, { plan, ...draft }) => {
    setSeed({
      plan,
      draft,
      id: p.id,
      title: titleFor(p),
      variant: label(alfa),
      bank: best.bank,
      rival: label(best),
    });
    setTab("sim");
    save(null);
    requestAnimationFrame(() =>
      document
        .querySelector(".portraitNav")
        ?.scrollIntoView({ block: "start" }),
    );
  };
  const switchBank = (k, plan) => {
    setBank(k);
    setRival(plan || mode);
  };
  const nav = (
    <div className="portraitNav">
      <div className="switcher">
        {Object.entries({
          matrix: "Сравнение",
          timeline: "Динамика",
          sim: "Симулятор",
        }).map(([v, t]) => (
          <button
            key={v}
            aria-pressed={tab === v}
            onClick={() => {
              if (v !== tab) setSeed(null);
              setTab(v);
              save(null);
            }}
          >
            {v === "sim" && <FlaskConical size={16} />}
            {t}
          </button>
        ))}
      </div>
      {tab === "matrix" && (
        <button
          className="link"
          disabled={!current}
          onClick={() => {
            focusDetails();
            requestAnimationFrame(() =>
              document
                .querySelector(".profileFields input")
                ?.focus({ preventScroll: true }),
            );
          }}
        >
          <Plus size={16} />
          Создать портрет
        </button>
      )}
    </div>
  );
  return (
    <div className="portraitPage">
      {nav}
      <PriceSources rows={data.excludedSources} />
      {incomplete && (
        <p className="productHint">
          Пакет «{incomplete.plan}» исключён из сравнения.{" "}
          {incomplete.missingFee}{" "}
          {incomplete.docs?.[0] && (
            <External
              href={
                "/api/file/" +
                encodeURIComponent(incomplete.docs[0]) +
                "#page=15"
              }
            >
              Условия на стр. 15
            </External>
          )}
        </p>
      )}
      {tab !== "matrix" &&
        data.prices.some((r) => r.bank === "sber" && r.estimate) && (
          <p className="productHint">
            Сбер · при снятии наличных или пересечении лимита одной операцией
            показываем оценку. В динамике и симуляторе учитываем цены с
            подтверждёнными комиссиями.
          </p>
        )}
      {tab === "sim" ? (
        <Simulation seed={seed} data={data} mode={mode} access={access} />
      ) : (
        <>
          {tab === "matrix" && (
            <Summary
              results={results}
              data={data}
              query={query}
              simulate={simulate}
              mode={fixed ? "fixed" : mode}
              onPick={(p, k) => choose(p, k, true)}
            />
          )}
          <section className="card portraits">
            <div className="spread">
              <div className="switcher">
                {["ИП", "ЮЛ"].map((k) => (
                  <button
                    key={k}
                    aria-pressed={segment === k}
                    onClick={() => {
                      setSegment(k);
                      setId("");
                      save(null);
                    }}
                  >
                    {k === "ЮЛ" ? "Юридические лица" : k}
                  </button>
                ))}
              </div>
              <button className="link" onClick={() => go("sources")}>
                Расчёт доступен · {active.length} из{" "}
                {Object.keys(db.banks).length} банков <ArrowRight size={15} />
              </button>
            </div>
            <div className="pControls">
              <Select
                label="Годовая выручка"
                options={bands}
                value={band}
                onChange={(v) => {
                  setBand(v);
                  setId("");
                  save(null);
                }}
              />
              <Select
                label="Клиент"
                options={accessOptions}
                value={access}
                onChange={(v) => {
                  setAccess(v);
                  changeMode(mode);
                }}
              />
              <Select
                label="Подбор пакета"
                options={modes}
                value={mode}
                onChange={changeMode}
              />
              {data.presets.some((p) => p.name) && (
                <Select
                  label="Набор портретов"
                  options={{ all: "Все портреты", mine: "Мои портреты" }}
                  value={mine ? "mine" : "all"}
                  onChange={(v) => {
                    setMine(v === "mine");
                    setId("");
                    save(null);
                  }}
                />
              )}
              {tab === "matrix" && (
                <>
                  <Select
                    label="Банки в сравнении"
                    options={{
                      "": "С расчётом",
                      pair: "Альфа и конкурент",
                      all: "Все банки",
                    }}
                    value={scope}
                    onChange={setScope}
                  />
                  <Select
                    label="Отображение цен"
                    options={{
                      cost: "Стоимость, ₽",
                      delta: "К Альфе, ₽",
                      percent: "К Альфе, %",
                    }}
                    value={view}
                    onChange={setView}
                  />
                </>
              )}
            </div>
            {tab === "timeline" ? (
              <Timeline
                data={data}
                items={items}
                current={current}
                banks={historical}
                setId={setId}
                mode={mode}
                access={access}
              />
            ) : (
              <>
                {access !== "new" && data.vtb?.note && scope !== "pair" && (
                  <p className="productHint">
                    {data.vtb.note}{" "}
                    <button className="link" onClick={() => go("sources")}>
                      Проверить источники
                    </button>
                  </p>
                )}
                <Matrix
                  results={results}
                  vtb={access === "new" ? null : data.vtb}
                  banks={banks}
                  current={current}
                  choose={choose}
                  view={view}
                />
                <p className="productHint">
                  {fixed ? "Выбран отдельный пакет. " : ""}
                  {mode === fit
                    ? "Сначала подбираем пакет с наименьшим числом направлений с доплатой, затем сравниваем цену."
                    : "Для каждого банка берём самую низкую стоимость месяца с комиссиями."}{" "}
                  {view !== "cost"
                    ? "Отклонение считаем от цены Альфы. При нулевой базе показываем рубли."
                    : ""}{" "}
                  {fixed && (
                    <button className="link" onClick={() => changeMode(mode)}>
                      Вернуть автоподбор
                    </button>
                  )}
                </p>
                {sberEstimate && (
                  <p className="productHint">
                    Сбер ·{" "}
                    {sberEstimate.offers.sber.cashNotice &&
                      "комиссия за снятие взята из уведомления банка. "}
                    {sberEstimate.offers.sber.transferReview &&
                      "Нужно уточнить комиссию за перевод, который пересёк лимит. "}
                    Оценка не влияет на место Альфы.{" "}
                    <button
                      className="link"
                      onClick={() => choose(sberEstimate.p, "sber", true)}
                    >
                      Посмотреть расчёт
                    </button>
                  </p>
                )}
                <details className="method">
                  <summary>Условия сравнения и ограничения</summary>
                  <p>
                    Выводы агента относятся к выбранным пакетам. Для каждого
                    портрета сравниваем Альфу с самым дешёвым из выбранных
                    предложений других банков. При равной цене учитываем все
                    совпадения. Если есть более дешёвый пакет Альфы, показываем
                    его отдельно.
                  </p>
                  <p>
                    Для гипотезы пересчитываем до трёх изменений одновременно.
                    Проверяем бесплатные лимиты, ставки, цену пакета и подписки.
                    Шаг для лимитов — 1 000 ₽ или один платёж, для цен — 10 ₽,
                    для ставки — 0,01 процентного пункта. Приоритет у вариантов
                    с меньшим числом изменений. Гипотезы показывают стоимость
                    для клиента. Влияние на доходность банка требует отдельной
                    оценки.
                  </p>
                  <p>
                    В первой строке портрета указаны поступления за месяц и
                    платежи юрлицам. Ниже — годовая выручка в млн ₽. 80% и 20%
                    обозначают основной и менее частый сценарии внутри группы.
                    Эти ориентиры не используются как веса.
                  </p>
                  <p>
                    Считаем активные направления по отдельности — зачисления,
                    платежи ЮЛ, переводы себе и другим физлицам, снятие. Каждый
                    вид с комиссией считается один раз. Место определяется по
                    полной цене выбранных пакетов. При равной цене банки делят
                    место.
                  </p>
                  <p>
                    Москва, активный месяц без промо. ИП переводит себе внутри
                    банка, другим физлицам — по реквизитам в другой банк. Для
                    снятия выбран банкомат своего банка. Для ВТБ предполагаем
                    регистрацию в Москве и действующий пакет. Плата за одну
                    физическую карту входит в стоимость снятия. У
                    Райффайзенбанка учитываем дневной лимит карты «Мир». По типу
                    клиента исключаем пакеты с известными ограничениями. Для
                    «Ноль за обслуживание» нужно проверить выручку до 350 млн ₽
                    и другие требования. Для остальных пакетов доступность
                    подключения требует проверки. Прочерк означает, что полного
                    расчёта нет.
                  </p>
                </details>
              </>
            )}
          </section>
          {tab === "matrix" && current && (
            <>
              <div className="card pairPanel">
                <h2>Разбор портрета · {titleFor(current)}</h2>
                {access !== "new" && selectedBank === "vtb" && vtbGap && (
                  <p className="productHint">
                    {vtbGap}{" "}
                    <External href={data.vtb.document.url}>
                      Сборник ВТБ
                    </External>
                  </p>
                )}
                <div className="pair">
                  <div>
                    <Logo bank="alfa" />
                    <span>Альфа-Банк</span>
                    <Select
                      label="Базовый пакет портрета"
                      options={plans("alfa")}
                      value={a}
                      onChange={setBase}
                    />
                  </div>
                  {selectedBank && (
                    <div>
                      <Select
                        label="Банк для портрета"
                        options={Object.fromEntries(
                          competitors.map((k) => [k, bankName(k)]),
                        )}
                        value={selectedBank}
                        onChange={(k) => switchBank(k)}
                      />
                      <Select
                        label="Пакет конкурента"
                        options={plans(selectedBank)}
                        value={b}
                        onChange={setRival}
                      />
                    </div>
                  )}
                </div>
              </div>
              <Details
                key={current.id}
                simulate={simulate}
                selected={current}
                data={data}
                base={a}
                rival={b}
                bank={selectedBank}
                access={access}
                onBase={setBase}
                onRival={switchBank}
                save={(values) => {
                  save(values);
                  requestAnimationFrame(() =>
                    document
                      .querySelector(".savePortrait")
                      ?.scrollIntoView({ block: "center" }),
                  );
                }}
              />
              {saving && (
                <SaveForm
                  profile={saving}
                  close={() => save(null)}
                  onSaved={(p) => {
                    save(null);
                    setId(p.id);
                    setBand("");
                    refresh((v) => v + 1);
                    document.querySelector(".portraits")?.scrollIntoView();
                  }}
                />
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
