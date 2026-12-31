import { foldAreas, regionLabel } from "./rateAreas";
import {
  lastCalculation,
  rememberCalculation,
  matrixRequest,
  MatrixCosts,
} from "./MatrixCosts";
import { GroupPicker, useGroup, groupLink } from "./ComparisonGroups";
import { Alerts, MonthlyCosts, usePortraits } from "./Insights";
import { Gap, gapPrices, Monitor, SweepProgress } from "./Monitoring";
import { Scenario } from "./Scenario";
import React, { useEffect, useLayoutEffect, useState } from "react";
import { ArrowRight, Plus } from "lucide-react";
import {
  api,
  Btn,
  useApp,
  Logo,
  date,
  dayLabel,
  money,
  Select,
  Panel,
  Empty,
  External,
} from "./ui";
import { RunSchedule } from "./RunSchedule";
import { News } from "./Overview";
import SiteChanges from "./SiteChanges";
import { bandSummary } from "./FeeBands";
import { DailyFindings, focusRows } from "./ChangeNotes";
import { Sources, openSource } from "./Documents";
import { ComparisonCoverage } from "./ComparisonCoverage";

const banks = (db) =>
  Object.fromEntries(Object.entries(db.banks).map(([k, v]) => [k, v[0]]));
const fmt = (n) =>
  Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(n);
const amount = (r) =>
  r.individual
    ? "Индивидуально"
    : r.tiers?.length
      ? "По диапазонам"
      : r.amount == null
        ? "Уточнить"
        : fmt(r.amount) + " " + (r.unit || "");
const unique = (values) =>
  Object.fromEntries(
    [...new Set(values.filter(Boolean))].sort().map((v) => [v, v]),
  );
function filterOptions(label, obj) {
  return { "": label, ...obj };
}

export function Dashboard() {
  const { db, go, show, bankName } = useApp();
  const { digest: d, coverage: c } = db;
  const [portraits, error] = usePortraits();
  const findings = focusRows(db);
  const updates = [
    ...d.history,
    ...d.future.filter((x) => !d.history.some((y) => y.id === x.id)),
  ];
  const [chosen, setChosen] = useState(() =>
    db.rows.some((r) => r.service === "monthly")
      ? "monthly"
      : db.rows[0]?.service || "monthly",
  );
  const list = db.rows.filter((r) => r.service === chosen);
  const head = foldAreas(list, db.tariffZones).sort(
    (a, b) => a.amount - b.amount,
  );
  const current = d.created;
  const basePending = db.docs
    .filter((x) => x.bank === "alfa" && x.active)
    .flatMap((x) =>
      x.rows
        .filter(
          (r) =>
            !r.approved &&
            r.status !== "rejected" &&
            r.method === "parser" &&
            r.service === chosen &&
            r.plan &&
            r.clause,
        )
        .map((r) => ({ ...r, doc: x.id })),
    );
  return (
    <>
      <Monitor />
      <Alerts featured={findings} />
      <div className="dashboard">
        <div className="dailyColumn">
          <DailyFindings items={findings} />
          <section className="card daily digest">
            <div className="spread">
              <h2>За последние сутки</h2>
              <button
                className="link"
                onClick={() => show({ type: "archive" })}
              >
                Архив обзоров <ArrowRight size={16} />
              </button>
            </div>
            <small>
              {date(current, true)} МСК{d.partial ? " · Неполные данные" : ""}
            </small>
            {!updates.length && (
              <p>Подтверждённых изменений тарифов за сутки нет.</p>
            )}
            {!!updates.length &&
              updates
                .filter((r) => !findings.some((f) => f.eventKey === r.eventKey))
                .map((r, i) => (
                  <button
                    className="line flex"
                    key={i}
                    onClick={() => show({ type: "rate", row: r })}
                  >
                    <Logo bank={r.bank} />
                    <span>
                      {bankName(r.bank)} · {r.plan} ·{" "}
                      {db.services[r.service]?.[0] || r.service}
                      <small>
                        {bandSummary(r) ||
                          (r.tiers?.length
                            ? amount(r)
                            : money(r.before, r.service, r.unit) +
                              " → " +
                              amount(r))}{" "}
                        ·{" "}
                        {r.start
                          ? "с " + dayLabel(r.start)
                          : "дата действия уточняется"}
                        {r.areas?.length > 1
                          ? " · " + regionLabel(r)
                          : r.region
                            ? " · " + r.region
                            : ""}
                      </small>
                    </span>
                  </button>
                ))}
            {d.comparisons?.map((r, i) => (
              <button
                className="line"
                key={i}
                onClick={() => show({ type: "rate", row: r })}
              >
                {bankName(r.bank)} · {r.plan} относительно Альфы «{r.basePlan}»
                · {r.delta > 0 ? "+" : ""}
                {fmt(r.delta)} {r.unit.includes("%") ? "п. п." : r.unit}
              </button>
            ))}
            {d.news.slice(0, 5).map((n) => (
              <div key={n.url} className="line">
                <External href={n.url}>{n.title}</External>
                <small className="digestSource">
                  {n.editorial ? "Редакция · " : ""}
                  {n.source ||
                    (n.bank ? bankName(n.bank) : "Market Watch")} ·{" "}
                  {db.topics[n.topic]} · {dayLabel(n.date)}
                </small>
              </div>
            ))}
            {d.news.length > 5 && (
              <button className="link" onClick={() => go("news")}>
                Все новости Market Watch <ArrowRight size={16} />
              </button>
            )}
            {d.events.slice(0, 5).map((p, i) => (
              <div key={i} className="line">
                <External href={p.url}>{p.title}</External>
                <small className="digestSource">
                  {p.bank && db.banks[p.bank] && (
                    <>
                      <Logo bank={p.bank} />
                      {bankName(p.bank)} ·{" "}
                    </>
                  )}
                  {p.kind}
                </small>
              </div>
            ))}
            {d.events.length > 5 && (
              <button className="link" onClick={() => go("products")}>
                Перейти ко всем продуктам →
              </button>
            )}
            {d.pages?.length > 0 && (
              <details className="method limitations discoveryLinks">
                <summary>
                  Впервые замечены ссылки в каталогах · {d.pages.length}
                </summary>
                <p>
                  Дата появления ссылки у Радара может отличаться от даты
                  запуска продукта.
                </p>
                <div>
                  {d.pages.map((p) => (
                    <div key={p.bank + p.url} className="line">
                      <small>{bankName(p.bank)}</small>
                      <External href={p.url}>{p.title}</External>
                    </div>
                  ))}
                </div>
                <button
                  type="button"
                  className="link"
                  onClick={() => go("products")}
                >
                  Сравнить продукты <ArrowRight size={16} />
                </button>
              </details>
            )}
            {d.attention.length > 0 && (
              <details className="method limitations">
                <summary>Что осталось проверить</summary>
                {d.attention.map((a, i) => (
                  <p key={i}>{a}</p>
                ))}
              </details>
            )}
          </section>
          <MonthlyCosts data={portraits} error={error} />
          <section className="card ratesList">
            <div className="spread">
              <h2>Сверенные ставки</h2>
              <button className="link" onClick={() => go("matrix")}>
                Сравнить с Альфой <ArrowRight size={16} />
              </button>
            </div>
            <div className="filters flex">
              <Select
                label="Услуга"
                options={Object.fromEntries(
                  Object.entries(db.services)
                    .filter(
                      ([k]) =>
                        k === "monthly" || db.rows.some((r) => r.service === k),
                    )
                    .map(([k, v]) => [k, v[0]]),
                )}
                value={chosen}
                onChange={setChosen}
              />
              <small>
                {new Set(list.map((r) => r.bank)).size} из {c.length} банков
              </small>
            </div>
            {!!basePending.length && (
              <details className="method">
                <summary>На проверке в Альфе · {basePending.length}</summary>
                {basePending.map((r) => (
                  <button
                    key={r.id}
                    className="spread line"
                    onClick={() => show({ type: "map", id: r.doc, row: r })}
                  >
                    <span>{r.plan}</span>
                    <b>{amount(r)}</b>
                  </button>
                ))}
              </details>
            )}
            {(!db.account || db.account.admin) &&
              !db.docs.some((d) => d.bank === "alfa" && d.active) &&
              !list.some((r) => r.bank === "alfa") && (
                <div className="hint">
                  Для сравнения с Альфой{" "}
                  <button
                    onClick={() => show({ type: "upload", bank: "alfa" })}
                  >
                    загрузите сборник
                  </button>{" "}
                  или{" "}
                  <button onClick={() => show({ type: "source" })}>
                    добавьте ссылку
                  </button>
                  .
                </div>
              )}
            <div className="priceRow head">
              <span>Банк</span>
              <span>Пакет</span>
              <span>Ставка</span>
            </div>
            {head.map((r) => (
              <button
                className="priceRow rate"
                key={r.id}
                onClick={() => show({ type: "rate", row: r })}
              >
                <span className="flex">
                  <Logo bank={r.bank} />
                  {bankName(r.bank)}
                </span>
                <span>
                  {r.plan}
                  <small>
                    {[r.segment, regionLabel(r)].filter(Boolean).join(" · ")}
                  </small>
                </span>
                <b>{amount(r)}</b>
              </button>
            ))}
            {!list.length && <Empty>Нет подтверждённых условий</Empty>}
          </section>
        </div>
        <aside className="rail">
          <ComparisonCoverage portraits={portraits} />
          <SiteChanges compact />
          <News compact />
        </aside>
      </div>
    </>
  );
}

export function Matrix() {
  return (
    <>
      <RatesMatrix />
      <Scenario />
    </>
  );
}
function RatesMatrix() {
  const { db, bankName, show, go, initialBank } = useApp();
  const cohort = useGroup(
    initialBank && initialBank !== "alfa" ? initialBank : "auto",
  );
  const peer = cohort.key;
  const [previous] = useState(lastCalculation);

  const [missing, setMissing] = useState({});
  const [references, setReferences] = useState({});
  const [referenceGaps, setReferenceGaps] = useState({});
  const [showPrices, setShowPrices] = useState(false);
  const [loading, setLoading] = useState(true);
  const [attempt, retry] = useState(0);
  const [filters, set] = useState({
    segment: previous ? (previous.profile.startsWith("org") ? "ЮЛ" : "ИП") : "",
    region: previous?.terms.region || "Москва",
    category: "",
    as_of: previous?.on || previous?.end || db.today,
  });
  const calculation = matrixRequest(cohort.group, filters, previous);
  const [confirmed, update] = useState([]),
    [issues, setIssues] = useState([]),
    [zones, setZones] = useState([]),
    [error, fail] = useState(""),
    [prefs, save] = useState(db.preferences);
  const key = [filters.segment, filters.region, filters.category].join("|"),
    plan = prefs[key] || "";
  const [plans, choose] = useState({});
  const selection = { ...plans, alfa: plan };
  // Clear the previous quotes before the browser can paint a new date or scope.
  useLayoutEffect(() => {
    const request = new AbortController();
    setLoading(true);
    update([]);
    setIssues([]);
    setMissing({});
    setReferences({});
    setReferenceGaps({});
    setZones([]);
    fail("");
    api("compare", { ...filters, plan, detail: true }, request.signal)
      .then((r) => {
        if (!request.signal.aborted) {
          if (r.asOf !== filters.as_of) {
            throw Error(
              "Сервис вернул ставки на другую дату. Запросите данные ещё раз.",
            );
          }
          update(r.rows);
          setMissing(r.missing);
          setReferences(r.references || {});
          setReferenceGaps(r.referenceGaps || {});
          setIssues(r.issues);
          setZones(r.zones.filter((z) => z.regions.length > 1));
        }
      })
      .catch((e) => {
        if (!request.signal.aborted) fail(e.message);
      })
      .finally(() => {
        if (!request.signal.aborted) setLoading(false);
      });
    return () => request.abort();
  }, [key, filters.as_of, plan, db.desk.asOf, attempt]);
  const filter = (id, label, opts) => (
    <Select
      label={label}
      options={filterOptions(label, opts)}
      value={filters[id]}
      onChange={(v) => set((previous) => ({ ...previous, [id]: v }))}
    />
  );
  const [preview, toggle] = useState(false);
  const expertIds = new Set(
    db.review.questions
      .filter((q) => q.kind === "exception")
      .flatMap((q) => q.members.map((m) => m.row)),
  );
  const proposed = db.docs
    .filter((d) => d.active && !d.referenceOnly)
    .flatMap((d) =>
      d.rows
        .filter(
          (r) =>
            expertIds.has(r.id) &&
            (!filters.category || filters.category === r.category) &&
            (!filters.segment ||
              [filters.segment, "Все"].includes(r.segment)) &&
            (!filters.region ||
              [filters.region, "Россия"].includes(r.region)) &&
            r.start <= filters.as_of &&
            (!r.end || r.end >= filters.as_of),
        )
        .map((r) => ({ ...r, bank: d.bank, doc: d.id, candidate: true })),
    );
  const visible = foldAreas(confirmed, zones);
  const rows = preview ? [...visible, ...proposed] : visible;
  const peers = Object.keys(db.banks).filter((b) => b !== "alfa");
  const covered = new Set(confirmed.map((r) => r.bank));
  const ids = [
    "alfa",
    ...(cohort.group
      ? cohort.group.banks.filter((k) => k !== "alfa")
      : peer === "all"
        ? peers
        : peer === "auto"
          ? peers
              .toSorted(
                (a, b) => Number(covered.has(b)) - Number(covered.has(a)),
              )
              .slice(0, 4)
          : peers.includes(peer)
            ? [peer]
            : []),
  ];
  const services = Object.keys(db.services).filter(
    (k) =>
      rows.some((r) => r.service === k) ||
      issues.some((i) => i.service === k) ||
      ids.some((bank) => references[bank]?.[k]?.length) ||
      (filters.category
        ? Object.values(missing).some((v) => v[k])
        : [
            "monthly",
            "payment",
            "person",
            "own",
            "withdraw",
            "cash",
            "subscription",
          ].includes(k)),
  );
  function matrixCell(bank, service) {
    const plan = selection[bank];
    const matches = (row) =>
      row.bank === bank &&
      row.service === service &&
      (!plan || row.plan === plan);
    const values = rows.filter(matches);
    if (values.length) return { values };
    const gap = {
      bank,
      service,
      filters,
      plan,
      references: (references[bank]?.[service] || []).filter(
        (item) => !plan || item.plan === plan,
      ),
      referenceGap: referenceGaps[bank],
      counts: missing[bank]?.[service],
      issue: issues.find(matches),
      other:
        !!plan &&
        confirmed.some((r) => r.bank === bank && r.service === service),
    };
    const info = gapPrices(gap);
    return { values, gap, info };
  }
  const table = services.map((service) => ({
    service,
    cells: ids.map((bank) => ({ bank, ...matrixCell(bank, service) })),
  }));
  const withPrices = table.some((row) =>
    row.cells.some((cell) => cell.info?.length),
  );
  async function pick(bank, v) {
    if (bank === "alfa") {
      try {
        await api("compare", { ...filters, plan: v, remember: true });
        save({ ...prefs, [key]: v });
      } catch (e) {
        fail(e.message);
      }
    } else choose({ ...plans, [bank]: v });
  }
  return (
    <section id="rates" className="card">
      <div className="spread">
        <h2>Ставки по услугам на дату</h2>
        <small>Разница = конкурент − Альфа</small>
      </div>
      <div className="flex filters">
        {filter("segment", "Все сегменты", {
          ИП: "ИП",
          ЮЛ: "Юридические лица",
        })}
        {filter(
          "region",
          "Все регионы",
          unique([
            "Москва",
            filters.region,
            ...(db.knownAreas ||
              db.docs.flatMap((d) => d.rows.map((r) => r.region))),
            ...db.sources.map((s) => s.region),
            ...Object.values(db.checks).flatMap(
              (c) => c.attempts?.map((x) => x.region) || [],
            ),
          ]),
        )}
        {filter("category", "Все направления", db.categories)}
        <GroupPicker
          asAlfa
          directory={cohort}
          label="Банки в матрице"
          extra={{
            auto: "Альфа и 4 банка",
            all: "Все банки",
            ...Object.fromEntries(
              peers.map((k) => [k, "Альфа и " + bankName(k)]),
            ),
          }}
        />
        <a
          className="ixTo"
          href={groupLink("indices", cohort)}
          onClick={() => rememberCalculation(cohort, calculation)}
        >
          Расходы и индексы <ArrowRight size={16} />
        </a>
        <input
          type="date"
          aria-label="На дату"
          value={filters.as_of}
          onChange={(e) => {
            const day = e.target.value;
            if (day) set((previous) => ({ ...previous, as_of: day }));
          }}
        />
      </div>
      {cohort.group && <MatrixCosts query={calculation} />}
      <p className="hint">
        {loading ? (
          <span role="status">Загружаю ставки…</span>
        ) : error ? null : (
          <>
            Сверенные ставки есть у {ids.filter((b) => covered.has(b)).length}{" "}
            из {ids.length} банков.{" "}
            {!plan && "Выберите пакет Альфы для расчёта разницы. "}Нажмите
            ячейку, чтобы увидеть источник или причину пропуска.
          </>
        )}
      </p>
      <div className="flex matrixChoices">
        <label className="pendingChoice">
          <input
            type="checkbox"
            checked={showPrices}
            disabled={!showPrices && !withPrices}
            onChange={(e) => setShowPrices(e.target.checked)}
          />
          Показать справочные цены
        </label>
        {proposed.length > 0 && (
          <label className="pendingChoice">
            <input
              type="checkbox"
              checked={preview}
              onChange={(e) => toggle(e.target.checked)}
            />
            Показать спорные условия · {proposed.length}
          </label>
        )}
        <button className="link" onClick={() => go("review")}>
          Разбор условий · вопросов {db.review.total} <ArrowRight size={14} />
        </button>
      </div>
      {showPrices && !loading && !error && (
        <p role="status" className="hint">
          {withPrices
            ? "Нужно уточнить, применимы ли справочные цены к выбранным условиям. Они не влияют на разницу и рейтинг."
            : "Для выбранных условий нет справочных цен."}
        </p>
      )}
      {preview && (
        <p className="hint">
          Спорные условия выделены цветом и не участвуют в расчёте разницы.
        </p>
      )}
      {error && (
        <p role="alert">
          {error}{" "}
          <button
            className="link"
            type="button"
            onClick={() => retry((n) => n + 1)}
          >
            Загрузить ставки ещё раз
          </button>
        </p>
      )}
      {issues.length > 0 && (
        <details className="sourceContext">
          <summary>Вне сравнения · {issues.length}</summary>
          {issues.map((issue) => (
            <div key={issue.id}>
              <b>
                {bankName(issue.bank)} · {issue.plan} · {issue.region}
              </b>
              <p>{issue.reason}</p>
              {issue.source && (
                <External href={issue.source}>Местные условия</External>
              )}
              {issue.options?.map((option) => (
                <button
                  className="link"
                  key={option.id}
                  onClick={() => show({ type: "doc", id: option.doc })}
                >
                  {option.loc} · {option.quote}
                </button>
              ))}
            </div>
          ))}
        </details>
      )}
      {zones.length > 0 && (
        <details className="sourceContext">
          <summary>
            Одинаковые условия в нескольких регионах · {zones.length}
          </summary>
          {zones.map((z) => (
            <div key={z.sources[0].id}>
              <b>
                {bankName(z.bank)} · {z.plan} · {db.services[z.service]?.[0]} ·{" "}
                {amount(z)}
              </b>
              <div className="flex">
                {z.sources.map((source) => (
                  <button
                    className="link"
                    key={source.id}
                    onClick={() =>
                      show({
                        type: "rate",
                        row: confirmed.find((r) => r.id === source.id),
                      })
                    }
                  >
                    {source.region}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </details>
      )}
      <div className="scroll ratesGrid">
        <table
          className="matrix"
          aria-busy={loading}
          data-as-of={loading || error ? undefined : filters.as_of}
        >
          <thead>
            <tr>
              <th>Услуга</th>
              {ids.map((b) => (
                <th key={b}>
                  <div className="flex">
                    <Logo bank={b} />
                    {bankName(b)}
                  </div>
                  <Select
                    label={"Пакет · " + bankName(b)}
                    value={selection[b] || ""}
                    onChange={(v) => pick(b, v)}
                    options={{
                      "": "Все пакеты",
                      ...unique(
                        rows.filter((r) => r.bank === b).map((r) => r.plan),
                      ),
                    }}
                  />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {!loading &&
              !error &&
              table.map(({ service: k, cells }) => (
                <tr key={k}>
                  <th>{db.services[k][0]}</th>
                  {cells.map(({ bank: b, values, gap, info }) => {
                    return (
                      <td key={b}>
                        {!values.length ? (
                          <Gap {...gap} prices={showPrices ? info : []} />
                        ) : (
                          values.map((r) => (
                            <button
                              key={r.id}
                              onClick={() =>
                                show(
                                  r.candidate
                                    ? { type: "map", id: r.doc, row: r }
                                    : { type: "rate", row: r },
                                )
                              }
                            >
                              {r.candidate && (
                                <span className="tag amber">На проверке</span>
                              )}
                              {r.warning && (
                                <span className="tag amber">
                                  Обновление не удалось
                                </span>
                              )}
                              {r.alternatives?.length > 0 && (
                                <span className="tag amber">
                                  Источники расходятся
                                </span>
                              )}
                              <b>{amount(r)}</b>
                              {r.packagePrice?.caption && (
                                <small>
                                  {r.packagePrice.preferential ? (
                                    <>
                                      Базовая плата · с льготой{" "}
                                      {money(r.packagePrice.preferential)}
                                    </>
                                  ) : (
                                    r.packagePrice.caption
                                  )}
                                </small>
                              )}
                              <small>
                                {r.plan} · {r.segment || "Сегмент не указан"} ·{" "}
                                {regionLabel(r) || "Регион не указан"}
                              </small>
                              {b !== "alfa" && r.delta != null && (
                                <span
                                  className={r.delta > 0 ? "plus" : "minus"}
                                >
                                  {r.delta > 0 ? "+" : ""}
                                  {fmt(r.delta)}{" "}
                                  {r.unit.includes("%") ? "п. п." : r.unit}
                                </span>
                              )}
                            </button>
                          ))
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      {!loading && !error && !services.length && (
        <Empty>Для этого профиля нет сверенных ставок.</Empty>
      )}
    </section>
  );
}

function BankBooks() {
  const { db, go } = useApp();
  const c = db.coverage;
  const verified = c.filter((x) => x.documents);
  const review = db.review.total;
  return (
    <section className="card bankCoverage">
      <div className="spread">
        <h2>Сборники банков</h2>
        <button
          className="link"
          onClick={() => go("docs")}
          aria-label="Открыть сборники"
        >
          {verified.length} из {c.length}
          <ArrowRight size={16} />
        </button>
      </div>
      {c.map((x) => (
        <button
          key={x.bank}
          className="bankStatus"
          onClick={() => openSource(x.bank)}
        >
          <Logo bank={x.bank} />
          <span className="grow">{x.name}</span>
          <small>
            {x.documents
              ? x.documents + " док."
              : db.references?.some((r) => r.bank === x.bank)
                ? "Только справка"
                : "Нет документов"}
          </small>
        </button>
      ))}
      <div className="workQueue">
        {[
          ["Документы", db.docs.filter((x) => x.active).length, "docs"],
          ["Сверенные ставки", db.rows.length, "matrix"],
          ["Вопросы эксперту", review, "review"],
        ].map(([label, n, key]) => (
          <button key={key} className="spread" onClick={() => go(key)}>
            <span>{label}</span>
            <b>{fmt(n)}</b>
          </button>
        ))}
      </div>
    </section>
  );
}

export function Manage() {
  const { db, show, activity } = useApp(),
    b = db.budget,
    j = db.job;
  return (
    <>
      <div className="dashboard sourcesLayout">
        <section className="card daily">
          <div className="spread">
            <h2>Проверка рынка</h2>
            {!db.account || db.account.admin ? (
              <Btn icon={Plus} onClick={() => show({ type: "source" })}>
                Добавить источник
              </Btn>
            ) : null}
          </div>
          <RunSchedule />
          <SweepProgress activity={activity} details />
          <p>
            {j?.target === "drain"
              ? j.stage +
                ". Обработано задач — " +
                fmt(j.processed || 0) +
                ", осталось " +
                fmt(db.pending)
              : activity?.running && activity?.sweep
                ? activity.stage
                : j
                  ? j.stage +
                    " · " +
                    j.done.length +
                    " из " +
                    j.keys.length +
                    " · " +
                    date(j.created, true)
                  : db.coverage.some((x) => x.date)
                    ? "Последняя попытка · " +
                      date(
                        db.coverage
                          .filter((x) => x.date)
                          .map((x) => x.date)
                          .sort()
                          .at(-1),
                        true,
                      ) +
                      " МСК"
                    : "Банки ещё не проверяли"}
          </p>
          {j &&
            Object.entries(j.errors).map(([k, v]) => (
              <small key={k}>
                {db.banks[k]?.[0] || k} · {v}
              </small>
            ))}
          <div className="metrics">
            {[
              ["Расход за день", fmt(b.spent) + " ₽"],
              ["Резерв", fmt(b.reserved) + " ₽"],
              ["Лимит", fmt(b.limit) + " ₽"],
              ["Очередь", fmt(db.pending)],
              [
                "Прогноз на разбор",
                b.enabled ? "≈ " + fmt(b.estimate) + " ₽" : "Модель отключена",
              ],
            ].map(([label, v]) => (
              <div key={label}>
                <small>{label}</small>
                <strong>{v}</strong>
              </div>
            ))}
          </div>
          <p className="hint">
            С учётом резерва доступно{" "}
            {fmt(Math.max(0, b.limit - b.spent - b.reserved))} ₽.{" "}
            {b.groups > 0 &&
              "Строки Excel объединены в группы. Повторные запросы могут увеличить стоимость разбора. "}
            {b.incomplete > 0 &&
              "Частично обработано страниц — " + b.incomplete + "."}
          </p>
          <details className="method amounts">
            <summary>Расходы по моделям</summary>
            {b.models.map((m) => (
              <small key={m.model}>
                {m.model} · запросов {m.calls} · {fmt(m.cost)} ₽
              </small>
            ))}
          </details>
          <div className="scroll">
            <table className="matrix coverage">
              <thead>
                <tr>
                  <th>Банк</th>
                  <th>Документы</th>
                  {Object.values(db.categories).map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {db.coverage.map((c) => (
                  <tr key={c.bank}>
                    <th>
                      <span className="bankOption">
                        <Logo bank={c.bank} />
                        {c.name}
                      </span>
                    </th>
                    <td>{c.documents}</td>
                    {Object.keys(db.categories).map((k) => (
                      <td key={k}>{c.categories[k] || "—"}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <small>
            Числа в категориях показывают количество обнаруженных ссылок.
            Полнота требует проверки.
          </small>
        </section>
        <BankBooks />
      </div>
      <Sources />
    </>
  );
}

export function SourceForm() {
  const { db, submit, close } = useApp(),
    [bank, set] = useState("alfa");
  return (
    <Panel title="Добавить источник">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const f = Object.fromEntries(new FormData(e.target));
          if (
            await submit("sources", {
              ...f,
              bank: bank === "_feed" ? "rss" : bank || f.bank,
            })
          )
            close();
        }}
      >
        <Select
          label="Банк"
          value={bank}
          options={{
            ...banks(db),
            "": "Новый банк",
            _feed: "Новостная лента RSS",
          }}
          onChange={set}
        />
        {!bank && (
          <>
            <input name="name" required placeholder="Название банка" />
            <input
              name="bank"
              pattern="[a-z][a-z0-9_]{1,39}"
              placeholder="Код латиницей"
              required
            />
          </>
        )}
        {bank === "_feed" ? (
          <>
            <input name="name" required placeholder="Название ленты" />
            <input type="hidden" name="kind" value="rss" />
          </>
        ) : (
          <Select
            name="kind"
            label="Тип источника"
            options={{
              page: "Страница тарифов",
              file: "Прямая ссылка на документ",
              catalog: "Каталог",
              press: "Пресс-центр",
            }}
          />
        )}
        <input type="url" name="url" required placeholder="https://" />
        {bank !== "_feed" && (
          <>
            <input
              name="region"
              placeholder="Регион на сайте, если требуется"
            />
            <input
              name="segment"
              placeholder="Сегмент на сайте, если требуется"
            />
          </>
        )}
        <Btn view="primary" type="submit">
          Сохранить
        </Btn>
      </form>
    </Panel>
  );
}
export function Archive() {
  const [items, set] = useState([]);
  useEffect(() => {
    api("digests?summary=true").then(set);
  }, []);
  return (
    <Panel title="Архив обзоров">
      {items.map((d) => (
        <details key={d.created}>
          <summary className="line">
            {date(d.created, true)} · версия {d.revision}
          </summary>
          {d.attention.map((a) => (
            <p key={a}>{a}</p>
          ))}
          {d.history.map((r) => (
            <p key={r.id}>
              <External href={"/api/file/" + r.doc}>
                {r.plan} · {bandSummary(r) || amount(r)}
              </External>
            </p>
          ))}
          {d.news.map((n) => (
            <p key={n.url}>
              <External href={n.url}>{n.title}</External>
            </p>
          ))}
        </details>
      ))}
      {!items.length && <Empty>Нет опубликованных обзоров</Empty>}
    </Panel>
  );
}
