import React from "react";

const units = { RUB: "₽", USD: "USD", EUR: "€", CNY: "CNY" };
const raw = (n) => typeof n === "string" && /^-?\d+(?:\.\d+)?$/u.test(n);

function format(num, unit) {
  if (!raw(num)) return "нет данных";
  const [whole, decimal = ""] = num.split(".");
  const fraction = decimal.replace(/0+$/u, "");
  return (
    whole.replace(/\B(?=(\d{3})+(?!\d))/gu, "\u00a0") +
    (fraction ? "," + fraction : "") +
    "\u00a0" +
    unit
  );
}

export function isQuoteChange(row) {
  const x = row?.quoteChange;
  return (
    row?.kind === "quote" &&
    row.comparable === true &&
    !row.warning &&
    !!row.url &&
    !!x?.after &&
    Array.isArray(x.fields) &&
    x.fields.length > 0 &&
    Object.hasOwn(units, x.currency)
  );
}

function rates(data) {
  if (raw(data?.rate)) return format(data.rate, "%");
  if (raw(data?.low) && raw(data?.high))
    return format(data.low, "%") + " – " + format(data.high, "%");
  if (raw(data?.low)) return "от " + format(data.low, "%");
  if (raw(data?.high)) return "до " + format(data.high, "%");
  return "нет данных";
}

export function QuoteMovement({ item }) {
  if (!isQuoteChange(item)) return null;
  const { fields, before, after, currency } = item.quoteChange;
  const first = before == null && fields.includes("offer");
  if (!before && !first) return null;
  const rows = [];
  function add(label, a, b) {
    if (a !== b && (a || b !== "нет данных")) rows.push([label, a, b]);
  }
  if (first || fields.some((f) => ["rate", "low", "high"].includes(f)))
    add("Ставка", before && rates(before), rates(after));
  for (const [key, label] of [
    ["income", "Доход"],
    ["reserve", "В копилку"],
  ])
    if (first || fields.includes(key))
      add(
        label,
        before && format(before[key], units[currency]),
        format(after[key], units[currency]),
      );
  if (
    (first || fields.includes("rank")) &&
    Number.isInteger(after.rank) &&
    (first || Number.isInteger(before?.rank))
  )
    add("Место", before?.rank, after.rank);
  if (!rows.length && !first) return null;
  return (
    <span className="rsQuoteMovement">
      <span>{first ? "Впервые в сравнении задания" : "Изменился расчёт"}</span>
      {rows.map(([key, a, b]) => (
        <span className="rsQuoteLine" key={key}>
          <span>{key}</span>
          <span>
            {a != null && (
              <>
                {a} <span aria-label="теперь">→</span>{" "}
              </>
            )}
            <strong>{b}</strong>
          </span>
        </span>
      ))}
    </span>
  );
}
