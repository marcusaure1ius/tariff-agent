import React from "react";
import { money } from "./ui";
import "./feeBands.css";

function interval(t, monthly) {
  const n = (v) =>
    Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 6 });
  const lower = t.lower != null && (!monthly || t.lower !== 0);
  const upper = t.upper != null;
  if (!upper && !lower) return monthly ? "Любая сумма" : "По условию";
  const bottom = lower ? (monthly ? "Свыше " : "От ") + n(t.lower) : "";
  const top = upper ? (lower ? " до " : "До ") + n(t.upper) : "";
  return bottom + top;
}

function fee(t, currency) {
  const cash = (v) =>
    money(v, null, currency === "RUB" ? "₽" : currency || "ед.");
  return (
    [
      t.percent != null && money(t.percent, null, "%"),
      t.fixed != null && cash(t.fixed),
      t.minimum != null && "от " + cash(t.minimum),
      t.maximum != null && "до " + cash(t.maximum),
    ]
      .filter(Boolean)
      .join(" · ") || "См. условие"
  );
}

export function FeeBands({ row }) {
  if (!row.tiers?.length || row.individual) return null;
  const monthly = row.packagePrice?.kind === "progressive";
  return (
    <table
      className="feeBands"
      aria-label={
        monthly
          ? "Комиссия за переводы по частям суммы"
          : "Комиссии по диапазонам"
      }
    >
      <thead>
        <tr>
          <th scope="col">{monthly ? "Переводы за месяц, ₽" : "Диапазон"}</th>
          <th scope="col">{monthly ? "Ставка на часть суммы" : "Комиссия"}</th>
        </tr>
      </thead>
      <tbody>
        {row.tiers.map((t, i) => (
          <tr key={i}>
            <th scope="row">
              {interval(t, monthly)}
              {t.condition && <small>{t.condition}</small>}
            </th>
            <td>{fee(t, row.currency)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
