import React, { useEffect, useState } from "react";
import { api, date, External, Panel, useApp } from "./ui";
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

function PackageChanges({ rows }) {
  return (
    <section className="pagePrices" aria-label="По пакетам РКО">
      <p>
        Банк изменил данные на странице. Для расчёта сверьте тарифный сборник и
        регион.
      </p>
      {rows.map(({ plan, service, before, after }) => (
        <article key={plan + " · " + service}>
          <b>
            {plan} · {service}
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

export function PagePanel({ id, onDismiss }) {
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
                <button
                  className="link"
                  onClick={() => visit([...history, p.previous])}
                >
                  Предыдущая редакция от {date(p.previousDate, true)}
                </button>
                {p.packageChanges?.length > 0 ? (
                  <>
                    <PackageChanges rows={p.packageChanges} />
                    <details>
                      <summary>Разница в тексте страницы</summary>
                      <TextChanges p={p} />
                    </details>
                  </>
                ) : (
                  <TextChanges p={p} />
                )}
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
        <p>Изменился порядок строк или адрес страницы.</p>
      )}
    </>
  );
}
