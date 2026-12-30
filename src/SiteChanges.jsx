import React, { useState } from "react";
import { ArrowRight, ChevronRight, Search } from "lucide-react";
import { useApp, date, Btn, Logo } from "./ui";
import "./site-changes.css";

import { filterSite, normalizeSearch } from "./noticeSearch";

export function RevisionChoices({ sites }) {
  const { db, go } = useApp();
  return (
    <div className="revisionChoices" role="group" aria-label="Вид изменений">
      <button aria-pressed={!sites} onClick={() => go("history")}>
        Подтверждённые тарифы
      </button>
      <button aria-pressed={sites} onClick={() => go("history?tab=sites")}>
        На сайтах банков{db.siteTotal > 0 && <span> · {db.siteTotal}</span>}
      </button>
    </div>
  );
}

export default function SiteChanges({ compact = false }) {
  const { db, show, go, bankName } = useApp();
  const [q, query] = useState("");
  const [limit, more] = useState(20);
  const terms = normalizeSearch(q).split(/\s+/).filter(Boolean);
  const all = db.siteChanges || [];
  const rows = all
    .map((r) => filterSite(r, bankName(r.bank), q))
    .filter(Boolean);
  const shown = rows.slice(0, compact ? 3 : limit);
  if (compact && !shown.length) return null;
  return (
    <section
      className={"card webChanges" + (compact ? " summaryWeb" : "")}
      aria-label="Изменения на сайтах банков"
    >
      {!compact && <RevisionChoices sites />}
      <div className="spread">
        <h2>На сайтах банков</h2>
        {compact ? (
          <button
            className="jump"
            aria-label="Все изменения на сайтах банков"
            onClick={() => go("history?tab=sites")}
          >
            <ArrowRight />
          </button>
        ) : (
          !!all.length && (
            <label className="webSearch">
              <Search size={17} />
              <input
                type="search"
                aria-label="Поиск по изменениям сайтов"
                placeholder="Банк, пакет, срок или сумма"
                value={q}
                onChange={(event) => {
                  query(event.target.value);
                  more(20);
                }}
              />
            </label>
          )
        )}
      </div>
      <p className="sub">
        {compact
          ? "Изменения в тексте страниц. Действующие тарифы сверяйте по сборникам."
          : "Время показывает, когда Радар заметил изменение. Проверьте дату действия и регион в сборнике перед расчётом."}
      </p>
      {!compact &&
        !!all.length &&
        (db.siteTotal > all.length || terms.length > 0) && (
          <small role="status">
            {db.siteTotal > all.length
              ? "Поиск по последним " +
                all.length +
                " из " +
                db.siteTotal +
                ". "
              : ""}
            Найдено · {rows.length}
          </small>
        )}
      {!!shown.length && (
        <div>
          {shown.map((r) => (
            <button
              className="webNote line"
              key={r.id}
              onClick={() =>
                show({
                  type: "official",
                  id: r.page,
                  selectedTerms: r.selectedTerms,
                })
              }
            >
              <Logo bank={r.bank} />
              <span className="webFact">
                <span className="webByline">
                  <b>{bankName(r.bank)}</b>
                  <time dateTime={new Date(r.at * 1000).toISOString()}>
                    {date(r.at * 1000, true)} МСК
                  </time>
                </span>
                <span>{r.title}</span>
                {r.scope && <small>{r.scope}</small>}
                <b className="webAmounts">{r.body}</b>
              </span>
              {compact ? (
                <ChevronRight size={17} aria-hidden="true" />
              ) : (
                <span className="webOpen">
                  Сравнить редакции <ArrowRight size={16} />
                </span>
              )}
            </button>
          ))}
        </div>
      )}
      {!compact && !all.length && (
        <p className="webEmpty">
          Пока нет сопоставимых изменений. Для сравнения нужны две успешные
          проверки одной страницы с разными условиями.
        </p>
      )}
      {!compact && !!all.length && !shown.length && (
        <p className="webEmpty">
          Совпадений нет.{" "}
          <button
            className="link"
            onClick={() => {
              query("");
              more(20);
            }}
          >
            Сбросить поиск
          </button>
        </p>
      )}
      {!compact && shown.length < rows.length && (
        <Btn view="outlined" onClick={() => more((n) => n + 20)}>
          Показать ещё · {rows.length - shown.length}
        </Btn>
      )}
    </section>
  );
}
