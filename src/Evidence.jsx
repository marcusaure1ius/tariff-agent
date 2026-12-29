import React from "react";
import { date, External } from "./ui";

export function fileTarget(id, loc) {
  const page = /^Стр\. (\d+)$/.exec(loc || "");
  return "/api/file/" + id + (page ? "#page=" + page[1] : "");
}

export function Evidence({ row }) {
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
          {row.geographicRule === "national"
            ? "действует общая ставка по России"
            : "применяются местные условия"}
        </p>
      )}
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
      <pre>{row.quote}</pre>
      {groups.map(
        ([name, items]) =>
          items?.length > 0 && (
            <details
              key={name}
              className="sourceContext"
              open={name !== groups[0][0]}
            >
              <summary>
                {name} · {items.length}
              </summary>
              {items.map((item, i) => (
                <div key={i}>
                  <small>
                    {item.loc}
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
