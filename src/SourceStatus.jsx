import React, { useState } from "react";
import { api, date, External } from "./ui";

const channels = {
  tariffs: "Тарифные документы",
  news: "Market Watch",
  catalog: "Каталог продуктов",
};
const labels = {
  checked: "Получены",
  partial: "Частично",
  failed: "Недоступно",
  empty: "Нет документов",
  never: "Нет проверок",
  queued: "В очереди",
};
const states = {
  ok: "Получено",
  deferred: "Отложено",
  error: "Не загружено",
  parse_error: "Не разобрано",
};
const kinds = {
  page: "Страница",
  file: "Документ",
  press: "Пресс-центр",
  rss: "Лента",
  catalog: "Каталог",
  terms: "Условия",
  product: "Продукт",
};

export function when(value) {
  return value ? date(value, true) + " МСК" : "нет данных";
}

export function Timings({ row }) {
  const dates = row.freshness || {},
    received = dates.tariffs?.lastReceived;
  return (
    <>
      {row.date && <small>Последняя попытка · {when(row.date)}</small>}
      {received && received !== row.lastSuccess && (
        <small>Получили файл · {when(received)}</small>
      )}
      <small className={row.stale ? "dataOld" : ""}>
        Разобрали тарифы · {when(row.lastSuccess)}
        {row.stale ? " · старше суток" : ""}
      </small>
      {row.lastVerified && (
        <small>Подтвердили условия · {when(row.lastVerified)}</small>
      )}
      {dates.news && (
        <small>Проверили новости · {when(dates.news.lastSuccess)}</small>
      )}
      {!!row.errors && (
        <small>
          Не загрузили · {row.errors}. Сайт не вернул данные по запросу.
        </small>
      )}
      {!!row.parseErrors && (
        <small>
          Не разобрали · {row.parseErrors}. Файл получен, содержание требует
          проверки.
        </small>
      )}
      {!!row.pending && (
        <small>
          Отложили · {row.pending}. Ссылки остались в очереди из-за лимита
          обхода.
        </small>
      )}
      {row.reasons?.map((r) => (
        <small key={r.reason}>
          {r.reason} · {r.count}
        </small>
      ))}
    </>
  );
}

export function SourceStatus({ bank, check, feed, causes }) {
  const [filter, setFilter] = useState("");
  const [history, setHistory] = useState(null);
  const [limit, setLimit] = useState(8);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  if (!check) return null;
  const attempts = check.attempts || [];
  const subset = attempts.filter((x) => !filter || filter === x.state);
  const openHistory = async () => {
    if (history) {
      setHistory(null);
      return;
    }
    wait(true);
    fail("");
    try {
      setHistory(
        await api(`sources/${encodeURIComponent(bank)}/history?summary=true`),
      );
    } catch (error) {
      fail(error.message);
    } finally {
      wait(false);
    }
  };
  return (
    <div className="sourceStatus">
      <div className="channelGrid">
        {Object.entries(check.freshness || {})
          .filter(([k, c]) =>
            feed ? k === "news" : k !== "catalog" || c.attemptedAt,
          )
          .map(([k, v]) => (
            <div key={k} data-state={v.status}>
              <span>
                <b>{channels[k]}</b>
                <em>{labels[v.status]}</em>
              </span>
              <small>Последняя попытка · {when(v.attemptedAt)}</small>
              {causes?.[k]?.map((c) => (
                <small key={c.code} className="channelCause">
                  <strong>
                    {c.label} · {c.count}
                  </strong>{" "}
                  {c.hint}
                </small>
              ))}
              {k === "tariffs" && v.lastReceived && (
                <small>Файл получен · {when(v.lastReceived)}</small>
              )}
              <small>
                {k === "tariffs" ? "Успешный разбор" : "Успешная проверка"} ·{" "}
                {when(v.lastSuccess)}
              </small>
            </div>
          ))}
      </div>
      {attempts.length > 0 && (
        <>
          <div
            className="sourceFilters"
            role="group"
            aria-label="Исходы проверки"
          >
            {[["", "Все"], ...Object.entries(states)].map(([key, text]) => {
              const count = attempts.filter(
                (r) => !key || r.state === key,
              ).length;
              return count ? (
                <button
                  key={key}
                  aria-pressed={key === filter}
                  type="button"
                  onClick={() => {
                    setFilter(key);
                    setLimit(8);
                  }}
                >
                  {text} · {count}
                </button>
              ) : null;
            })}
          </div>
          {!!check.skipped && (
            <small>
              Отложенные ссылки остались в очереди. Лимит на этот обход
              исчерпан.
            </small>
          )}
          <div className="sourceAttempts">
            {subset.slice(0, limit).map((r, i) => (
              <article key={i} data-state={r.state}>
                <b>
                  {[
                    states[r.state],
                    kinds[r.kind],
                    r.region,
                    r.segment,
                    r.method,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </b>
                <External href={r.url}>{r.url}</External>
                <small>{r.reason}</small>
              </article>
            ))}
          </div>
          {subset.length > limit && (
            <button
              type="button"
              className="link"
              onClick={() => setLimit(limit + 16)}
            >
              Ещё {Math.min(16, subset.length - limit)} из{" "}
              {subset.length - limit}
            </button>
          )}
        </>
      )}
      <button
        type="button"
        className="link"
        aria-expanded={!!history}
        disabled={busy}
        onClick={openHistory}
      >
        {busy ? "Загружаем…" : history ? "Скрыть историю" : "История проверок"}
      </button>
      {error && <small role="alert">{error}</small>}
      {history && (
        <div className="sourceHistory">
          {history.length === 0 && <small>Проверок пока нет</small>}
          {history.map((r, i) => (
            <article key={i}>
              <b>{when(r.date)}</b>
              <small>
                {feed ? "Публикации" : "Файлы"} · {r.count}
                {r.tables ? ` · Таблицы ${r.tables}` : ""} · Ошибки загрузки{" "}
                {r.errors} · Ошибки разбора {r.parseErrors} · Отложено{" "}
                {r.deferred}
              </small>
              {r.reason && <small>{r.reason}</small>}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
