import React from "react";
import { date, External } from "./ui";

export function fileTarget(id, loc) {
  const page = /^Стр\. (\d+)$/.exec(loc || "");
  return "/api/file/" + id + (page ? "#page=" + page[1] : "");
}

export function Evidence({ row, children }) {
  const groups = [
    ["Заголовки и область действия", row.context],
    ["Лимиты и связанные строки", row.supplements],
    ["Сноски", row.footnotes],
  ];
  return (
    <>
      {row.warning && (
        <div role="status" className="alert evidenceWarning">
          <b>Показана последняя подтверждённая версия</b>
          <div>Документ получен {date(row.warning.observed, true)}</div>
          <div>
            {date(row.warning.attemptedAt, true)} · {row.warning.reason}
          </div>
        </div>
      )}
      {row.requestedRegion && (
        <p className="hint">
          {row.requestedRegion} ·{" "}
          {row.geographicRule === "registration"
            ? "условия для клиентов с регистрацией в выбранном регионе"
            : row.geographicRule === "branch"
              ? "условия подразделения банка в выбранном регионе"
              : row.geographicRule === "national"
                ? "действует общая ставка по России"
                : "применяются местные условия"}
        </p>
      )}
      {children}
      {row.cell && (
        <p>
          <b>Ячейка {row.cell}</b> · {row.cellText}
        </p>
      )}
      {row.ocr && (
        <small>
          Текст распознан со скана. Сверьте цифры на странице документа.
        </small>
      )}
      {!row.approved && row.needsContext && !row.ocr && (
        <p className="hint">{row.needsContext}</p>
      )}
      {row.ruling && (
        <p>
          <b>Решение эксперта</b> · {row.ruling.reason}
        </p>
      )}
      {row.auto && row.proof?.effective && (
        <details className="sourceContext">
          <summary>Как агент подтвердил условие</summary>
          <div>
            Агент сверил источник, пакет, регион, сегмент, сумму и единицу
            измерения с оригиналом.
          </div>
          {row.proof.checked?.includes("pdf_grid") && (
            <div>
              В PDF отдельно сверены названия пакетов, границы объединённых
              ячеек и ставки каждой ступени.
            </div>
          )}
          <div>
            {row.proof.effective.loc} · {row.proof.effective.quote}
          </div>
          {row.proof.effective.until && (
            <div>
              Предыдущая редакция в реестре банка · {row.proof.effective.until}
            </div>
          )}
          {row.proof.effective.source?.startsWith("https://") &&
            row.proof.effective.pageDigest && (
              <div>
                <External href={row.proof.effective.source}>
                  Дата действия на сайте банка
                </External>
                <small>
                  Страница · {row.proof.effective.pageDigest.slice(0, 12)}
                </small>
              </div>
            )}
          <small>Версия документа · {row.proof.digest.slice(0, 12)}</small>
        </details>
      )}
      {row.packagePrice ? (
        <details className="sourceContext">
          <summary>Строка таблицы целиком</summary>
          <pre>{row.quote}</pre>
        </details>
      ) : (
        <pre>{row.quote}</pre>
      )}
      {groups.map(
        ([name, items]) =>
          items?.length > 0 && (
            <details
              key={name}
              className="sourceContext"
              open={!row.packagePrice && name !== groups[0][0]}
            >
              <summary>
                {name} · {items.length}
              </summary>
              {items.map((item, i) => (
                <div key={i}>
                  <small>
                    {row.doc && /^Стр\. \d+$/.test(item.loc) ? (
                      <External href={fileTarget(row.doc, item.loc)}>
                        {item.loc}
                      </External>
                    ) : (
                      item.loc
                    )}
                    {item.column && " · столбец " + item.column}
                  </small>
                  <div>
                    {item.marker && item.marker + " "}
                    {item.quote}
                    {item.source?.startsWith("https://") && (
                      <External href={item.source}>
                        Регион на сайте банка
                      </External>
                    )}
                  </div>
                </div>
              ))}
            </details>
          ),
      )}
    </>
  );
}
