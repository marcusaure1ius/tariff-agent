import { NewsDraft } from "./NewsDraft";
import { regionLabel } from "./rateAreas";
import SiteChanges, { RevisionChoices } from "./SiteChanges";
import { SectionData } from "./SectionData";
import React, { useState } from "react";
import {
  ArrowRight,
  ArrowDownRight,
  ArrowUpRight,
  FileText,
} from "lucide-react";
import {
  useApp,
  Logo,
  money,
  date,
  dayLabel,
  Btn,
  Select,
  Panel,
  Empty,
  External,
} from "./ui";

import { Evidence, fileTarget } from "./Evidence";
import { BandEdits, bandSummary, FeeBands } from "./FeeBands";
import { MarketBrief } from "./MarketBrief";
import { useNewsFilters, adjacentEvents } from "./useNewsFilters";
import { useNewsArchive } from "./useNewsArchive";
import { deferred } from "./deferred";

const NewsFilters = deferred(() => import("./NewsFilters"), "NewsFilters");

function PackageDiscount({ price }) {
  const terms = price.priorMonth;
  return (
    <div className="package-discount">
      <b>Когда плата снижается до {money(price.preferential)}</b>
      <p>
        За предыдущий календарный месяц достаточно выполнить одно из условий.
      </p>
      <ul>
        <li>
          Остаток на начало каждого дня составлял не меньше{" "}
          {money(terms.minOpeningBalance)}.
        </li>
        <li>
          По корпоративной карте оплатили покупки на сумму от{" "}
          {money(terms.cardPurchases)}.
        </li>
        <li>
          По зарплатному договору, заключённому после{" "}
          {dayLabel(terms.payrollAgreementAfter)}, перечислили от{" "}
          {money(terms.payroll)} как минимум на {terms.accounts} счетов
          сотрудников.
        </li>
      </ul>
      <p>
        Льгота не действует для счетов участников закупок и клиентов с
        соглашением о начислении процентов на остаток.
      </p>
      {price.promotion && <p>{price.promotion}</p>}
    </div>
  );
}

export function Changes({ compact = false }) {
  const { data, go, show, db, bankName } = useApp();
  const [key, set] = useState("all");
  if (
    !compact &&
    new URLSearchParams(location.hash.split("?")[1]).get("tab") === "sites"
  ) {
    return (
      <SectionData view="sites">
        <SiteChanges />
      </SectionData>
    );
  }
  const items = data.history.filter((r) => key === "all" || r.service === key);
  return (
    <section className="card">
      {!compact && <RevisionChoices sites={false} />}
      <div className="spread">
        <h2>{compact ? "Последние изменения" : "Изменения тарифов"}</h2>
        {compact ? (
          <button
            aria-label="Все изменения"
            className="jump"
            onClick={() => go("history")}
          >
            <ArrowRight />
          </button>
        ) : (
          <Select
            label="Фильтр по услуге"
            value={key}
            onChange={set}
            options={{
              all: "Все услуги",
              ...Object.fromEntries(
                Object.entries(db.services).map(([k, v]) => [k, v[0]]),
              ),
            }}
          />
        )}
      </div>
      {!items.length && <Empty>Пока нет подтверждённых изменений</Empty>}
      {items.slice(0, compact ? 4 : items.length).map((r, i) => {
        const up = r.amount > r.before,
          Icon = up ? ArrowUpRight : ArrowDownRight;
        return (
          <button
            className="line change"
            key={i}
            onClick={() => show({ type: "rate", row: r })}
          >
            <Logo bank={r.bank} />
            <span className="grow">
              <span className="spread">
                <b>{bankName(r.bank)}</b>
                {r.attention && (
                  <span className="tag amber">Резкое изменение</span>
                )}
                <small>{date(r.date, !compact)}</small>
              </span>
              <span className="sub">
                {db.services[r.service][0]}
                {(!compact || r.packagePrice) && " · " + r.plan}
                {r.areas?.length > 1 && " · " + regionLabel(r)}
              </span>
              {r.bandChanges?.length ? (
                <BandEdits row={r} />
              ) : (
                <span className="flex numbers">
                  {money(r.before, r.service, r.unit)}
                  <ArrowRight size={14} />
                  <strong
                    className={
                      r.amount === r.before ? "" : up ? "plus" : "minus"
                    }
                  >
                    {money(r.amount, r.service, r.unit)}{" "}
                    {r.amount != null &&
                      r.before != null &&
                      r.amount !== r.before && <Icon size={15} />}
                  </strong>
                </span>
              )}
              {r.packagePrice?.caption && (
                <small>{r.packagePrice.caption}</small>
              )}
              {r.kind && (
                <small>
                  {r.kind} ·{" "}
                  {r.start
                    ? "С " + dayLabel(r.start)
                    : "Дата действия не определена"}{" "}
                  {r.status === "scheduled" && " · Запланировано"}
                </small>
              )}
            </span>
          </button>
        );
      })}
    </section>
  );
}
const calendarDate = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Moscow",
});

function NewsDate({ item }) {
  const value = item.undated ? item.observed : item.date;
  if (!value) return null;
  const stamp = new Date(value);
  if (!Number.isFinite(stamp.getTime())) return null;
  return (
    <time
      dateTime={value}
      title={item.undated ? "Дата публикации неизвестна" : "Дата публикации"}
    >
      {item.undated && "Найдено "}
      {calendarDate.format(stamp).replace(/\s*г\.$/, "")}
    </time>
  );
}

const reasons = {
  bank: "Банк",
  product: "Направление",
  topic: "Тематика",
  undated: "Нет даты публикации",
  period: "Вне периода",
};
const matchesBy = {
  title: "в заголовке",
  summary: "в описании",
  meaning: "в пояснении",
  source: "в названии источника",
};

function SearchSummary({ phrase, search, showAll }) {
  if (!search || !phrase) return null;
  const counts = Object.entries(reasons).filter(
    ([key]) => search.excluded?.[key] > 0,
  );
  return (
    <div className="newsMatchSummary" role="status">
      <strong>
        «{phrase}» · во всей ленте {search.beforeFilters}
      </strong>
      {!!counts.length && (
        <>
          <p>Что скрыли фильтры</p>
          <ul>
            {counts.map(([key, title]) => (
              <li key={key}>
                {title} · {search.excluded[key]}
              </li>
            ))}
          </ul>
          {counts.length > 1 && (
            <small>Для каждой публикации указана первая причина.</small>
          )}
          <button className="link" onClick={showAll}>
            Показать все совпадения
          </button>
        </>
      )}
      {!search.beforeFilters && (
        <p>
          В сохранённых публикациях такой фразы нет. Попробуйте часть заголовка
          или проверьте, когда обновлялся источник.
        </p>
      )}
    </div>
  );
}

export function News({ compact = false }) {
  const { db, data, go } = useApp();
  const {
    items: selection,
    controls,
    showAll,
  } = useNewsFilters(data.news, db.today);
  const story =
    !compact && new URLSearchParams(location.hash.split("?")[1]).get("story");
  const total = data.newsCount ?? data.news.length;
  const archive = useNewsArchive(
    !compact && (total > data.news.length || !!controls.q),
    controls,
    story,
    [total, data.news[0]?.id, db.job?.finished].join("/"),
  );
  const items =
    archive?.items ??
    (story ? data.news.filter((x) => x.id === story) : selection);
  const found = archive?.total ?? items.length;
  const empty =
    !items.length && !archive?.loading && !archive?.error && !archive?.refresh;
  const ids = new Set(items.map((n) => n.id));
  const picks = archive
    ? archive.highlights
    : (db.intelligence?.highlights || []).filter(
        (n) => n.kind !== "found" && ids.has(n.id),
      );
  const filtered = !!(
    controls.q ||
    controls.banks.length ||
    controls.dates.dateFrom ||
    controls.topic !== "main" ||
    controls.product !== "any"
  );
  return (
    <>
      {story && (
        <button className="link" onClick={() => go("news")}>
          Ко всей ленте Market Watch
        </button>
      )}
      {!compact && !story && picks && (
        <MarketBrief items={picks} filtered={filtered} />
      )}
      {!compact && !story && <NewsFilters {...controls} />}
      <section className={compact ? "card" : "card newsPage"}>
        <div className="spread">
          <h2>{compact ? "Market Watch" : "Лента Market Watch"}</h2>
          {compact ? (
            <button
              aria-label="Все новости"
              className="jump"
              onClick={() => go("news")}
            >
              <ArrowRight />
            </button>
          ) : (
            <span className="newsCount" role="status">
              {archive?.loading && !items.length
                ? "Загружаем…"
                : (controls.q ? "По фильтрам · " : "Найдено ") + found}
            </span>
          )}
        </div>
        {!story && !archive?.error && (
          <SearchSummary
            phrase={controls.q}
            search={archive?.search}
            showAll={showAll}
          />
        )}
        {!story &&
          archive?.search &&
          !archive.loading &&
          !archive.error &&
          !archive.refresh && <NewsDraft controls={controls} />}
        {archive?.refresh && (
          <div className="archiveControl">
            <span>Лента изменилась</span>
            <button className="link" onClick={archive.reload}>
              Обновить
            </button>
          </div>
        )}
        {story && empty && <Empty>Публикация больше недоступна в ленте.</Empty>}
        {!story && !controls.q && empty && (
          <Empty>
            {!compact && data.news.length
              ? "По выбранным фильтрам новостей нет."
              : "Пока нет новостей."}
            {!compact && data.news.length > 0 && (
              <button onClick={showAll}>Посмотреть всю ленту · {total}</button>
            )}
            {compact && (
              <button onClick={() => go("news")}>Открыть ленту →</button>
            )}
          </Empty>
        )}
        {items.slice(0, compact ? 3 : items.length).map((n) => (
          <article className="line story" key={n.id || n.url}>
            <div className="storyMeta">
              <span className="storySource">
                {n.bank && !n.rss && db.banks[n.bank]?.[0] === n.source && (
                  <Logo bank={n.bank} />
                )}
                {n.editorial ? "Редакция · " : ""}
                {n.source}
              </span>
              {!compact && (
                <>
                  <span className={"tag " + n.topic}>
                    {adjacentEvents[n.event] || db.topics[n.topic]}
                  </span>
                  {n.category && n.category !== "other" && (
                    <span className="newsCategory">
                      {db.categories[n.category]}
                    </span>
                  )}
                </>
              )}
              <NewsDate item={n} />
            </div>
            {n.url ? (
              <External href={n.url}>{n.title}</External>
            ) : (
              <b>{n.title}</b>
            )}
            {!compact && controls.q && matchesBy[n.matchedField] && (
              <small className="newsMatchField">
                Совпадение {matchesBy[n.matchedField]}
                {n.matchedField === "meaning" && n.meaning
                  ? " · " + n.meaning
                  : ""}
              </small>
            )}
            {!compact && n.rssEdit && (
              <details className="method storyReason storyEdit">
                <summary>
                  Обновлено в источнике · {date(n.rssEdit.at, true)} МСК
                </summary>
                {n.rssEdit.title !== n.title && (
                  <p>
                    <b>Прежний заголовок</b> {n.rssEdit.title}
                  </p>
                )}
                {(n.rssEdit.summary || "") !== (n.summary || "") && (
                  <>
                    <p>
                      <b>Было</b> {n.rssEdit.summary || "Без описания"}
                    </p>
                    <p>
                      <b>Стало</b> {n.summary || "Без описания"}
                    </p>
                  </>
                )}
                <small>
                  По тому же адресу. Показана последняя правка. Всего замечено
                  правок · {n.rssEdit.number}.
                </small>
              </details>
            )}
            {!compact && n.reason && (
              <details className="method storyReason">
                <summary>Почему в ленте</summary>
                <p>
                  {n.reason} {n.meaning}
                </p>
                {n.discoveredAt && (
                  <External href={n.discoveredAt}>
                    Страница, где агент нашёл публикацию
                  </External>
                )}
                {n.observed && (
                  <small>Найдено · {date(n.observed, true)} МСК</small>
                )}
              </details>
            )}
            {!compact && n.summary && n.summary !== n.title && (
              <p>{n.summary}</p>
            )}
          </article>
        ))}
        {archive?.error && (
          <div className="archiveControl" role="alert">
            <span>{archive.error}</span>
            <button className="link" onClick={archive.more || archive.reload}>
              Повторить
            </button>
          </div>
        )}
        {archive?.more && !archive.error && (
          <div className="archiveControl">
            <small>
              Показано {items.length} из {found}
            </small>
            <Btn disabled={archive.loading} onClick={archive.more}>
              {archive.loading ? "Загружаем…" : "Показать ещё"}
            </Btn>
          </div>
        )}
      </section>
    </>
  );
}
export function Rate({ row: r }) {
  const { bankName, db, show } = useApp();
  const original = r.source || db.docs.find((d) => d.id === r.doc)?.url;
  return (
    <Panel title={db.services[r.service][0]}>
      <div className="flex">
        <Logo bank={r.bank} />
        <b>
          {bankName(r.bank)} · {r.plan}
        </b>
      </div>
      <h2>
        {r.before != null &&
          !r.tiers?.length &&
          money(r.before, r.service, r.unit) + " → "}
        {r.individual
          ? "Индивидуально"
          : r.tiers?.length
            ? "По диапазонам"
            : r.amount === null
              ? "Нужно уточнить"
              : r.unit
                ? money(r.amount, r.service, r.unit)
                : money(r.amount, r.service)}
      </h2>
      <div>
        <small>
          {r.loc} {r.clause && "· п. " + r.clause}{" "}
          {r.revision && "· редакция " + r.revision}
        </small>
        {r.analysis && (
          <div className="changeEvidence">
            <p>{r.analysis.scope}</p>
            <p>{r.analysis.impact}</p>
            {r.analysis.after?.amendment && (
              <p>
                <b>{r.analysis.after.amendment.loc}</b> ·{" "}
                {r.analysis.after.amendment.quote}
              </p>
            )}
            <p className={r.analysis.warning ? "checkWarning" : "checkNext"}>
              {r.analysis.action}
            </p>
          </div>
        )}
        {r.attention && (
          <div className="alert evidenceWarning">
            <b>Резкое изменение тарифа</b>
            {r.examples?.length > 0 && (
              <>
                <p>
                  Как меняется комиссия за переводы физлицам при объёмах из
                  стандартных портретов
                </p>
                {r.examples.map((x) => (
                  <div key={x.id}>
                    {x.segment} · {x.volume.toLocaleString("ru-RU")} ₽ в месяц ·{" "}
                    <b>
                      {Number(x.delta) > 0 ? "+" : ""}
                      {Number(x.delta).toLocaleString("ru-RU")} ₽
                    </b>
                  </div>
                ))}
                <small>
                  Расчёт по одной услуге. Итоговая стоимость пакета зависит от
                  других операций.
                </small>
              </>
            )}
            <p>{r.impact}</p>
          </div>
        )}
        {r.areas?.length > 1 && (
          <details className="sourceContext" open={r.areas.length <= 4}>
            <summary>
              {r.previous
                ? "Ставка изменилась в нескольких регионах"
                : "Регионы с одинаковой ставкой"}{" "}
              · {r.areas.length}
            </summary>
            {r.areas.map((a) => (
              <div className="spread" key={a.eventKey || a.id}>
                <b>{a.region}</b>
                <div className="flex">
                  {a.previous && (
                    <External href={fileTarget(a.previous, a.beforeLoc)}>
                      Было
                    </External>
                  )}
                  <External href={fileTarget(a.doc, a.loc)}>
                    {a.previous ? "Стало" : "Источник"}
                  </External>
                </div>
              </div>
            ))}
          </details>
        )}
        {r.previous && (
          <div className="versions">
            {[r.previous, r.doc].map((id, i) => (
              <div key={id}>
                <External href={fileTarget(id, i ? r.loc : r.beforeLoc)}>
                  {i ? "Новая версия" : "Прежняя версия"}
                </External>
                <pre>
                  {i
                    ? r.quote
                    : r.beforeQuote ||
                      db.docs
                        .find((x) => x.id === id)
                        ?.rows.find(
                          (x) =>
                            x.approved &&
                            [
                              "service",
                              "plan",
                              "segment",
                              "region",
                              "variant",
                              "unit",
                              "currency",
                              "period",
                            ].every((k) => x[k] === r[k]),
                        )?.quote ||
                      "Откройте оригинал"}
                </pre>
              </div>
            ))}
          </div>
        )}
        {r.selectionReason && (
          <p>
            <b>{r.selectionReason}</b>
          </p>
        )}
        <Evidence row={r}>
          {!r.packagePrice && <FeeBands row={r} />}
          {r.packagePrice && (
            <div className="price-basis">
              <strong>
                {r.packagePrice.kind === "base"
                  ? "Базовая плата за месяц"
                  : r.packagePrice.caption}
              </strong>
              <small>
                {regionLabel(r)} · {r.segment === "Все" ? "ИП и ЮЛ" : r.segment}{" "}
                · с {dayLabel(r.start)}
              </small>
              <FeeBands row={r} />
              {r.packagePrice.details?.map((detail) => (
                <small key={detail}>{detail}</small>
              ))}
              {r.packagePrice.registration && (
                <details className="registration-scope">
                  <summary>Где действует пакет</summary>
                  <small>
                    {r.packagePrice.registration.listed
                      ? "Только при регистрации в одном из регионов списка"
                      : "За исключением клиентов, зарегистрированных в одном из регионов списка"}
                  </small>
                  <small>{r.packagePrice.registration.areas.join(", ")}</small>
                </details>
              )}
              {r.packagePrice.priorMonth && (
                <PackageDiscount price={r.packagePrice} />
              )}
            </div>
          )}
        </Evidence>
        {r.doc && (
          <div className="flex">
            {" "}
            <External href={fileTarget(r.doc, r.loc)}>
              Открыть документ
            </External>
            {original?.startsWith("https://") && (
              <External href={original}>На сайте банка</External>
            )}
          </div>
        )}
        {r.alternatives?.length > 0 && (
          <div className="sourceContext">
            {r.alternatives.map((alternative) => (
              <div key={alternative.id}>
                <b>
                  {alternative.sourceType === "page"
                    ? "На тарифной странице"
                    : "В другом источнике"}{" "}
                  ·{" "}
                  {alternative.amount != null
                    ? money(
                        alternative.amount,
                        alternative.service,
                        alternative.unit,
                      )
                    : "Другие условия"}
                </b>
                <small>
                  {alternative.loc} ·{" "}
                  {alternative.start
                    ? "с " + alternative.start
                    : "начало действия не указано"}
                </small>
                <pre>{alternative.quote}</pre>
                <div className="flex">
                  {alternative.source && (
                    <External href={alternative.source}>
                      Источник расхождения
                    </External>
                  )}
                  <External href={fileTarget(alternative.doc, alternative.loc)}>
                    Копия на дату сбора
                  </External>
                </div>
              </div>
            ))}
          </div>
        )}
        {r.note && !r.packagePrice && <p>{r.note}</p>}
        {r.doc && (
          <>
            {!r.packagePrice && (
              <>
                <small>
                  {r.segment || "Сегмент не указан"} ·{" "}
                  {r.region || "Регион не указан"}
                </small>
                <small>
                  {r.start
                    ? "С " + dayLabel(r.start)
                    : "Начало действия не указано"}{" "}
                  {r.end && "до " + r.end}
                </small>
              </>
            )}
            {r.exception &&
              r.exception !== r.packagePrice?.details?.join(" ") &&
              r.exception !== r.footnotes?.map((x) => x.quote).join("\n") && (
                <p>{r.exception}</p>
              )}
            {["limit", "minimum", "maximum", "fixed", "percent"].map(
              (k, i) =>
                r[k] != null && (
                  <p key={k}>
                    {
                      [
                        "Лимит",
                        "Минимум",
                        "Максимум",
                        "Фиксированная часть",
                        "Процент",
                      ][i]
                    }{" "}
                    · {r[k]} {k === "limit" && r.limitUnit}
                  </p>
                ),
            )}
            {db.history
              .filter(
                (x) =>
                  x.plan === r.plan &&
                  x.service === r.service &&
                  x.bank === r.bank &&
                  [
                    "region",
                    "segment",
                    "unit",
                    "period",
                    "variant",
                    "currency",
                  ].every((k) => x[k] === r[k]),
              )
              .map((x) => (
                <p key={x.id}>
                  {date(x.date)} ·{" "}
                  {bandSummary(x) ||
                    (x.before != null && x.amount != null
                      ? money(x.before, x.service, x.unit) +
                        " → " +
                        money(x.amount, x.service, x.unit)
                      : x.kind)}
                </p>
              ))}
          </>
        )}
      </div>
      {r.doc && (
        <>
          {r.previous && (
            <External href={"/api/file/" + r.previous}>
              Предыдущая версия
            </External>
          )}
          <Btn icon={FileText} onClick={() => show({ type: "doc", id: r.doc })}>
            Все условия сборника
          </Btn>
        </>
      )}
    </Panel>
  );
}
