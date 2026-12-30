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

function rssCaption(counts) {
  return [
    "Новых · " + counts.new,
    counts.changed && "Исправлено · " + counts.changed,
    counts.dated && "Уточнена дата · " + counts.dated,
    counts.noOverlap && "Возможен пропуск",
  ]
    .filter(Boolean)
    .join(" · ");
}

function RssWindow({ counts }) {
  return (
    <small className="rssWindow">
      Проверено записей · {counts.examined}. Новых · {counts.new}. Исправлено ·{" "}
      {counts.changed}. Уточнена дата · {counts.dated}. Без изменений ·{" "}
      {counts.unchanged}. Пропущено · {counts.skipped}.
      {counts.skipped > 0 &&
        " Пропускаем повторы, ссылки за пределами источника и записи без заголовка или адреса."}
      {counts.noOverlap && (
        <strong className="channelCause">
          {" "}
          Нет общих ссылок с предыдущими проверками. Часть новостей могла выйти
          и исчезнуть из ленты между проверками.
        </strong>
      )}
      {counts.limited && (
        <span>
          {" "}
          Источник вернул больше записей. Проверили первые {counts.examined}.
        </span>
      )}
    </small>
  );
}

export function CheckResult({ check, feed }) {
  if (!check) return <span className="tag">Нет проверок</span>;
  const channel = check.freshness?.[feed ? "news" : "tariffs"];
  const failed =
    channel?.status === "failed" || (!channel && check.failed?.length);
  const parsed = Math.max(
    0,
    (check.count || 0) +
      (check.tableCount || 0) -
      (check.processingErrors?.length || 0),
  );
  const caption = feed
    ? failed
      ? "Лента недоступна"
      : check.rssWindow
        ? rssCaption(check.rssWindow)
        : "Новых записей · " + (check.count || 0)
    : parsed
      ? "Разобрано · " + parsed
      : check.pageIds?.length
        ? "Страниц с условиями · " + check.pageIds.length
        : failed
          ? "Не удалось проверить"
          : channel?.status === "queued"
            ? "В очереди"
            : "Нет разобранных документов";
  return (
    <span
      className={
        "tag " + (failed && !parsed ? "amber" : parsed ? "product" : "")
      }
    >
      {caption}
    </span>
  );
}

function Progress({ check }) {
  const { roster, followUp } = check;
  return (
    <>
      {roster?.total > 0 && (
        <div className="registryProgress">
          <b>Адреса реестра</b>
          <small>
            Запрошено {roster.attempted} из {roster.total} · Прочитано{" "}
            {roster.read} · Ошибок {roster.errors}
          </small>
          {(roster.deferred > 0 || roster.missing > 0) && (
            <small>
              Отложено {roster.deferred} · Нет записи о запросе {roster.missing}
            </small>
          )}
        </div>
      )}
      {(followUp?.previous > 0 ||
        followUp?.waiting > 0 ||
        check.filteredNavigation > 0) && (
        <div className="registryProgress">
          <b>Очередь ссылок</b>
          {followUp?.previous > 0 && (
            <small>
              Из прошлой очереди запросили {followUp.requested} из{" "}
              {followUp.previous}, включая запросы с ошибкой. Осталось{" "}
              {followUp.retained}.
            </small>
          )}
          {followUp?.removed > 0 && (
            <small>
              Вышли из очереди без запроса · {followUp.removed}. Радар исключил
              их из обхода или не нашёл повторно.
            </small>
          )}
          {followUp && (
            <small>
              Новых ссылок в очереди · {followUp.added}. Всего ожидают загрузки
              · {followUp.waiting}.
            </small>
          )}
          {check.pagePriority?.candidates > 0 && (
            <small>
              В прошлой очереди выбрали страницы с признаками тарифов или
              накоплений. Запросили {check.pagePriority.requested} из{" "}
              {check.pagePriority.candidates}.
              {check.pagePriority.promoted > 0 && (
                <> Вне очереди · {check.pagePriority.promoted}.</>
              )}
            </small>
          )}
          {check.timeoutDeferred?.length > 0 && (
            <small>
              После трёх тайм-аутов подряд отложили дополнительные ссылки ·{" "}
              {check.timeoutDeferred.length}. Проверим их в следующих обходах.
              Основные адреса из реестра остаются в работе.
            </small>
          )}
          {check.filteredNavigation > 0 && (
            <small>
              Вне обхода · {check.filteredNavigation}. Это ссылки на разделы для
              частных лиц, навигацию и карточки товаров, найденные на других
              страницах.
            </small>
          )}
        </div>
      )}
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
      <Progress check={check} />
      {feed && check.rssWindow && <RssWindow counts={check.rssWindow} />}
      <div className="channelGrid">
        {Object.entries(check.freshness || {})
          .filter(([k, c]) =>
            feed ? k === "news" : k !== "catalog" || c.attemptedAt,
          )
          .map(([k, v]) => (
            <div key={k} data-state={v.status}>
              <span>
                <b>{channels[k]}</b>
                <em>
                  {v.status === "empty"
                    ? k === "tariffs"
                      ? check.pageIds?.length
                        ? "Только страницы"
                        : "Нет разбора"
                      : k === "news"
                        ? "Нет публикаций"
                        : "Нет данных"
                    : labels[v.status]}
                </em>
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
              Отложенные ссылки остались в очереди. Чтобы узнать причину,
              выберите «Отложено».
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
              {feed && r.rssWindow ? (
                <RssWindow counts={r.rssWindow} />
              ) : (
                <small>
                  {feed ? "Публикации" : "Файлы"} · {r.count}
                  {r.tables ? ` · Таблицы ${r.tables}` : ""} · Ошибки загрузки{" "}
                  {r.errors} · Ошибки разбора {r.parseErrors} · Отложено{" "}
                  {r.deferred}
                </small>
              )}
              {r.reason && <small>{r.reason}</small>}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
