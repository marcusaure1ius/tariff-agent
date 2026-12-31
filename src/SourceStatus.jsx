import React, { useState } from "react";
import { api, date } from "./ui";
import { AddressSummary, SourceJournal } from "./SourceJournal";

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
function channelStatus(key, entry, check) {
  if (
    key === "tariffs" &&
    entry.status === "failed" &&
    (entry.checked || entry.parseErrors)
  )
    return "Нет разбора";
  if (entry.status !== "empty") return labels[entry.status];
  if (key === "tariffs")
    return check.pageIds?.length ? "Только страницы" : "Нет разбора";
  return key === "news" ? "Нет публикаций" : "Нет данных";
}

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
      <AddressSummary roster={row.roster} additional={row.additional} />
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
          Отложили · {row.pending}. Запросы остались в очереди. Причины видны в
          журнале источника.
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
  const partial =
    !feed &&
    check.processingErrors?.filter((entry) => entry[1] === "PdfOcrPartial")
      .length;
  if (partial)
    return (
      <span className="tag amber">
        {parsed ? "Разобрано · " + parsed + ". " : ""}
        Частично · {partial} PDF
      </span>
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
        : failed && !channel?.checked && !channel?.parseErrors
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
  const { followUp } = check;
  return (
    <>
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
  const [history, setHistory] = useState(null);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  if (!check) return null;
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
      <SourceJournal check={check}>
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
                  <em>{channelStatus(k, v, check)}</em>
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
      </SourceJournal>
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
              {!feed && (
                <AddressSummary roster={r.roster} additional={r.additional} />
              )}
              {r.reason && <small>{r.reason}</small>}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
