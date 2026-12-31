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

function percent(n) {
  return money(n, null, "%");
}

function deltaText(t) {
  const value = Number(t.deltaPp);
  return (value > 0 ? "+" : "−") + money(Math.abs(value), null, "п. п.");
}

function changeText(t) {
  return percent(t.before) + " → " + percent(t.after);
}

export function bandSummary(row) {
  if (!row.bandChanges?.length) return null;
  return row.bandChanges
    .map(
      (t) =>
        interval(t, true) + " ₽ · " + changeText(t) + " (" + deltaText(t) + ")",
    )
    .join(". ");
}

export function BandEdits({ row }) {
  if (!row.bandChanges?.length) return null;
  return (
    <span className="bandEdits">
      <small>Переводы за месяц</small>
      {row.bandChanges.map((t) => (
        <span className="bandEdit" key={t.lower}>
          <span>{interval(t, true)} ₽</span>
          <span>
            <b>{changeText(t)}</b>{" "}
            <span className="bandDelta">{deltaText(t)}</span>
          </span>
        </span>
      ))}
    </span>
  );
}

function ChangedFee({ row, tier }) {
  const edit = row.bandChanges?.find(
    (x) =>
      x.lower === tier.lower &&
      x.upper === tier.upper &&
      x.after === tier.percent,
  );
  if (!edit) return fee(tier, row.currency);
  return (
    <>
      <span className="changedFee">{changeText(edit)}</span>
      <small>{deltaText(edit)}</small>
    </>
  );
}

export function FeeBands({ row, caption, selectedLower = null }) {
  if (!row.tiers?.length || row.individual) return null;
  const monthly = row.packagePrice?.kind === "progressive";
  return (
    <table
      className={row.bandChanges?.length ? "feeBands isComparison" : "feeBands"}
      aria-label={
        monthly
          ? "Комиссия за переводы по частям суммы"
          : "Комиссии по диапазонам"
      }
    >
      {caption && <caption>{caption}</caption>}
      <thead>
        <tr>
          <th scope="col">{monthly ? "Переводы за месяц, ₽" : "Диапазон"}</th>
          <th scope="col">
            {monthly
              ? row.bandChanges?.length
                ? "Было → стало"
                : "Ставка на часть суммы"
              : "Комиссия"}
          </th>
        </tr>
      </thead>
      <tbody>
        {row.tiers.map((t, i) => (
          <tr
            key={i}
            className={
              selectedLower != null && t.lower === selectedLower
                ? "selectedBand"
                : undefined
            }
          >
            <th scope="row">
              {interval(t, monthly)}
              {selectedLower != null && selectedLower === t.lower && (
                <small>Диапазон из вопроса</small>
              )}
              {t.condition && <small>{t.condition}</small>}
            </th>
            <td>
              {monthly ? (
                <ChangedFee row={row} tier={t} />
              ) : (
                fee(t, row.currency)
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
