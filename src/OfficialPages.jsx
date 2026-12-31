import React, { useEffect, useState } from "react";
import { api, date, External, Panel, useApp } from "./ui";
import { termLabel } from "./noticeSearch";
import "./official-pages.css";

export function PageVersions({ bank }) {
  const { db, show } = useApp();
  const items = (db.officialPages || []).filter(
    (e) => e.bank === bank && e.active,
  );
  if (!items.length) return null;
  return (
    <details className="sourceRegistry pageVersions">
      <summary>Условия на сайте · {items.length}</summary>
      {items.map((p) => (
        <div key={p.id}>
          <button
            className="link"
            onClick={() => show({ type: "official", id: p.id })}
          >
            {p.title}
          </button>
          <small>
            {[
              p.region,
              p.segment,
              "Получено " + date(p.last, true),
              p.clipped && "Сохранены фрагменты",
              p.previous ? "Есть история" : "Первое наблюдение",
            ]
              .filter(Boolean)
              .join(" · ")}
          </small>
        </div>
      ))}
    </details>
  );
}

function PublishedChanges({ page, selectedTerms = [] }) {
  const deposits = !!page.termChanges?.length;
  const rows = deposits
    ? page.termChanges
        .map((row) => ({
          plan: row.plan,
          service: termLabel(row),
          selected: selectedTerms.includes(row.plan + " · " + termLabel(row)),
          before: [row.before],
          after: [row.after],
        }))
        .sort((a, b) => Number(b.selected) - Number(a.selected))
    : page.packageChanges;
  return (
    <section
      className="pagePrices"
      aria-label={deposits ? "По срокам депозита" : "По пакетам РКО"}
    >
      <p>
        {deposits && page.termChanges[0].amountRange
          ? "Ставки на сайте зависят от суммы и срока. Для суммы на границе проверьте оба соседних столбца. Окончательную ставку уточните в договоре."
          : deposits
            ? "Изменились годовые ставки на сайте. Точные условия банк покажет в заявке."
            : "Банк изменил данные на странице. Для расчёта сверьте тарифный сборник и регион."}
      </p>
      {rows.map(({ plan, service, before, after, selected }) => (
        <article key={plan + " · " + service}>
          <b>
            {plan} · {service}
            {selected && <span className="pageSearchHit">По запросу</span>}
          </b>
          <div
            className={
              before.length === 1 &&
              before[0].length < 14 &&
              after[0].length < 14
                ? "pagePair concise"
                : "pagePair"
            }
          >
            <div className="priorText">
              <b>Было</b>
              {before.map((x, i) => (
                <p key={i} className={x === after[i] ? "" : "pageNumber"}>
                  {x}
                </p>
              ))}
            </div>
            <div className="currentText">
              <b>Стало</b>
              {after.map((x, i) => (
                <p key={i} className={x === before[i] ? "" : "pageNumber"}>
                  {x}
                </p>
              ))}
            </div>
          </div>
        </article>
      ))}
    </section>
  );
}

export function PagePanel({ id, onDismiss, selectedTerms }) {
  const { bankName } = useApp();
  const [history, visit] = useState([id]);
  const current = history[history.length - 1];
  const [page, setPage] = useState(null);
  const [error, fail] = useState("");
  useEffect(() => {
    let active = true;
    fail("");
    api("sources/pages/" + encodeURIComponent(current))
      .then((data) => {
        if (active) setPage(data);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [current]);
  const p = page?.id === current ? page : null;
  return (
    <Panel title="Условия на сайте" onDismiss={onDismiss}>
      <section className="pageVersion">
        {history.length > 1 && (
          <button
            type="button"
            className="link"
            onClick={() => visit(history.slice(0, -1))}
          >
            К новой редакции
          </button>
        )}
        {error ? (
          <p role="alert">{error}</p>
        ) : !p ? (
          <p role="status">Загружаем редакцию…</p>
        ) : (
          <div key={current}>
            <small>
              {[bankName(p.bank), p.region, p.segment]
                .filter(Boolean)
                .join(" · ")}
            </small>
            <h3>{p.title}</h3>
            <External href={p.url}>Открыть страницу банка</External>
            <p>
              Радар увидел эту редакцию {date(p.first, true)} МСК
              {p.last !== p.first &&
                " и повторно получил её " + date(p.last, true) + " МСК"}
              . Дата наблюдения может отличаться от даты вступления условий в
              силу.
            </p>
            {p.previous && (
              <div className="versionDiff">
                <h4>Что изменилось</h4>
                {p.previousUnavailable ? (
                  <p className="pageWarning">
                    Предыдущую копию не удалось прочитать. Сравнение временно
                    недоступно. Ниже можно проверить текущий текст.
                  </p>
                ) : (
                  <>
                    <button
                      className="link"
                      onClick={() => visit([...history, p.previous])}
                    >
                      Предыдущая редакция от {date(p.previousDate, true)}
                    </button>
                    <EditionContext page={p} />
                  </>
                )}
                {!p.previousUnavailable &&
                  (p.packageChanges?.length > 0 || p.termChanges?.length > 0 ? (
                    <>
                      <PublishedChanges
                        page={p}
                        selectedTerms={id === p.id ? selectedTerms : undefined}
                      />
                      <details>
                        <summary>Разница в тексте страницы</summary>
                        <TextChanges p={p} />
                      </details>
                    </>
                  ) : (
                    <TextChanges p={p} />
                  ))}
              </div>
            )}
            <h4>{p.clipped ? "Сохранённые фрагменты" : "Текст с условиями"}</h4>
            <p>
              При расхождении приоритет у тарифного сборника. Текст страницы сам
              по себе не подтверждает ставку.
            </p>
            <pre className="termsText">{p.text}</pre>
            <small>SHA-256 · {p.hash}</small>
          </div>
        )}
      </section>
    </Panel>
  );
}

function EditionContext({ page }) {
  const { clipped, previousClipped, previousTitle } = page;
  return (
    <>
      {previousTitle && previousTitle !== page.title && (
        <p>Прежний заголовок страницы — «{previousTitle}».</p>
      )}
      {page.addressChanged && <p>Изменился адрес источника или страницы.</p>}
      {previousClipped !== undefined && clipped !== previousClipped && (
        <p className="pageWarning">
          {clipped
            ? "Теперь сохранились только фрагменты. Часть ограничений могла остаться за их пределами."
            : "В прошлый раз сохранились только фрагменты. В этой копии удалось прочитать весь блок условий."}
        </p>
      )}
    </>
  );
}

function TextChanges({ p }) {
  return (
    <>
      {p.removed.length > 0 && (
        <div className="priorText">
          <b>Было</b>
          <pre>{p.removed.join("\n")}</pre>
        </div>
      )}
      {p.added.length > 0 && (
        <div className="currentText">
          <b>Стало</b>
          <pre>{p.added.join("\n")}</pre>
        </div>
      )}
      {p.limited && (
        <small>
          Первые 30 строк каждого списка. Остальное доступно в тексте редакции.
        </small>
      )}
      {!p.added.length && !p.removed.length && (
        <p>
          {p.sameText
            ? "Сохранённый текст совпадает с предыдущей копией."
            : "Изменился порядок строк или адрес страницы."}
        </p>
      )}
    </>
  );
}
