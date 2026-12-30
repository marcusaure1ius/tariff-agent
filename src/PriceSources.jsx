import React from "react";
import { ChevronDown } from "lucide-react";
import { date, External, useApp } from "./ui";
import "./priceSources.css";

function when(value) {
  const full = value.length > 10;
  return (
    <time dateTime={value}>
      {date(value, full)}
      {full && " МСК"}
    </time>
  );
}

export function PriceSources({ rows, bank }) {
  const { bankName, go } = useApp();
  const visible = rows?.filter(
    (r) => !bank || bank === r.bank || r.bank === "alfa",
  );
  if (!visible?.length) return null;
  const names = [...new Set(visible.map((r) => bankName(r.bank)))];
  return (
    <details className="priceSources">
      <summary>
        <span>
          Часть цен исключена ·{" "}
          {names.slice(0, 3).map((name, index) => (
            <React.Fragment key={name}>
              {index > 0 && ", "}
              <span className="priceSourceName">{name}</span>
            </React.Fragment>
          ))}
          {names.length > 3 && " и ещё " + (names.length - 3)}
        </span>
        <ChevronDown size={16} aria-hidden="true" />
      </summary>
      <ul>
        {visible.map((r) => (
          <li key={r.doc}>
            <strong>
              {bankName(r.bank)} · {r.plans.join(", ")}
            </strong>
            <span>
              {r.status === "parse_error"
                ? "Не удалось прочитать документ"
                : r.status === "error"
                  ? "Не удалось загрузить документ"
                  : "Не удалось подтвердить актуальность документа"}
              {r.attemptedAt && <> · {when(r.attemptedAt)}</>}
            </span>
            <div>
              <button className="link" onClick={() => go("sources", r.bank)}>
                Проверки банка
              </button>
              {r.observed && (
                <External href={"/api/file/" + encodeURIComponent(r.doc)}>
                  Копия от {when(r.observed)}
                </External>
              )}
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}
