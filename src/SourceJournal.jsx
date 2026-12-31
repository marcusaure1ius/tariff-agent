import React, { useRef, useState } from "react";
import { External } from "./ui";

const states = {
  ok: "Получено",
  deferred: "Отложено",
  error: "Не загружено",
  parse_error: "Не разобрано",
  missing: "Нет записи о запросе",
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
const origins = { registered: "Реестр", additional: "Дополнительные ссылки" };
const failed = (row) => row.state === "error" || row.state === "parse_error";

export function AddressSummary({ roster, additional }) {
  if (!roster?.total) return null;
  return (
    <small className="addressSummary">
      Реестр · прочитано {roster.read} из {roster.total}
      {roster.errors > 0 && <> · ошибок {roster.errors}</>}
      {additional?.errors > 0 && <> · ошибок вне реестра {additional.errors}</>}
    </small>
  );
}

function Addresses({ data, title, inspect }) {
  if (!data?.total) return null;
  return (
    <div className="addressGroup">
      <b>{title}</b>
      <strong>
        Прочитано {data.read} из {data.total}
      </strong>
      <small>
        Запрошено {data.attempted} · Ошибок {data.errors}
        {data.deferred > 0 && <> · Отложено {data.deferred}</>}
        {data.missing > 0 && <> · Нет записи о запросе {data.missing}</>}
      </small>
      {data.errors > 0 && inspect && (
        <button
          type="button"
          className="link"
          onClick={inspect}
          aria-label={title + ". Показать ошибки"}
        >
          Показать ошибки
        </button>
      )}
    </div>
  );
}

function logRows(check) {
  const items = check.attempts || [];
  const scope = check.linkScope;
  if (!scope) return items;
  const known = new Set(scope.registered);
  return [
    ...items.map((row, i) => ({
      ...row,
      origin: known.has(i) ? "registered" : "additional",
    })),
    ...scope.missing.map((row) => ({
      ...row,
      state: "missing",
      origin: "registered",
      reason: "В журнале нет результата по этому адресу. Причина неизвестна.",
    })),
  ];
}

export function SourceJournal({ check, children }) {
  const log = useRef(null);
  const [scope, setScope] = useState("");
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(8);
  const { roster, linkScope } = check;
  const additional = linkScope?.additional;
  const rows = logRows(check);
  const group = rows.filter((row) => !scope || scope === row.origin);
  const subset = group.filter((row) =>
    filter === "failed" ? failed(row) : !filter || filter === row.state,
  );
  const choose = (origin, outcome = "") => {
    setScope(origin);
    setFilter(outcome);
    setLimit(8);
  };
  const inspect = (origin) => {
    const failures = rows.filter((row) => row.origin === origin && failed(row));
    if (!failures.length) return undefined;
    return () => {
      choose(
        origin,
        failures.every((row) => row.state === failures[0].state)
          ? failures[0].state
          : "failed",
      );
      log.current.focus({ preventScroll: true });
      log.current.scrollIntoView({ block: "start" });
    };
  };
  const outcomes = [["", "Все"], ...Object.entries(states)];
  if (group.some((row) => row.parseCode === "PdfOcrPartial")) {
    const label = group.some(
      (row) => row.state === "parse_error" && row.parseCode !== "PdfOcrPartial",
    )
      ? "Разбор не завершён"
      : "Частично прочитано";
    outcomes.find(([key]) => key === "parse_error")[1] = label;
  }
  if (
    group.some((row) => row.state === "parse_error") &&
    group.some((row) => row.state === "error")
  )
    outcomes.splice(1, 0, ["failed", "Все ошибки"]);
  return (
    <>
      {(roster?.total > 0 || additional?.total > 0) && (
        <section className="addressProgress" aria-label="Результат по адресам">
          <div>
            <Addresses
              data={roster}
              title="Адреса реестра"
              inspect={inspect("registered")}
            />
            <Addresses
              data={additional}
              title="Дополнительные ссылки"
              inspect={inspect("additional")}
            />
          </div>
          {roster?.read === roster?.total &&
            roster?.total > 0 &&
            additional?.errors > 0 && (
              <p>
                Все адреса реестра прочитаны. Ошибки возникли на дополнительных
                ссылках.
              </p>
            )}
          {!linkScope && (
            <small>
              В этой проверке нет разбивки журнала по реестру и дополнительным
              ссылкам.
            </small>
          )}
        </section>
      )}
      {children}
      {rows.length > 0 && (
        <section
          className="attemptLog"
          tabIndex={-1}
          ref={log}
          aria-label="Журнал проверки"
        >
          <b>Журнал проверки</b>
          <small>
            Для одного адреса может быть несколько записей. Загрузку страницы и
            разбор файла учитываем отдельно.
          </small>
          {additional?.total > 0 && roster?.total > 0 && (
            <div
              className="sourceFilters"
              role="group"
              aria-label="Группа адресов"
            >
              {[["", "Все адреса"], ...Object.entries(origins)].map(
                ([key, title]) => (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={key === scope}
                    onClick={() => choose(key)}
                  >
                    {title}
                  </button>
                ),
              )}
            </div>
          )}
          <div
            className="sourceFilters"
            role="group"
            aria-label="Исходы проверки"
          >
            {outcomes.map(([key, text]) => {
              const count = group.filter((row) =>
                key === "failed" ? failed(row) : !key || row.state === key,
              ).length;
              return count ? (
                <button
                  key={key}
                  aria-pressed={key === filter}
                  type="button"
                  onClick={() => choose(scope, key)}
                >
                  {text} · {count}
                </button>
              ) : null;
            })}
          </div>
          {group.some((row) => row.state === "deferred") && (
            <small>
              Отложенные ссылки остались в очереди. Чтобы узнать причину,
              выберите «Отложено».
            </small>
          )}
          <div className="sourceAttempts">
            {subset.slice(0, limit).map((row, i) => (
              <article key={i} data-state={row.state}>
                <b>
                  {[
                    row.parseCode === "PdfOcrPartial"
                      ? "Прочитано частично"
                      : states[row.state],
                    row.origin &&
                      (row.origin === "registered" ? "Реестр" : "Вне реестра"),
                    kinds[row.kind],
                    row.region,
                    row.segment,
                    row.method,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </b>
                <External href={row.url}>{row.url}</External>
                {row.reason && <small>{row.reason}</small>}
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
        </section>
      )}
    </>
  );
}
