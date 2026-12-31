import React from "react";
import { ArrowUp, Plus, Trash2 } from "lucide-react";
import { kinds } from "./placementModel";
import "./taskCashflow.css";

const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 6 });
export const emptyReserve =
  "Для отчислений нужна выручка или другие поступления. Начальный остаток в них не входит.";
export function flowError(task, placement) {
  const rows = task.terms.tax_flows || [];
  if (!rows.length) return "";
  if (!task.products.includes("tax"))
    return "Для этих операций выберите налоговую копилку или удалите операции.";
  if (!placement)
    return "Для операций по копилке нужен источник «Расчёт накоплений».";
  if (rows.some((x) => Number(x.offset) > Number(task.terms.days)))
    return "День операции выходит за пределы срока. Измените срок или укажите более ранний день.";
  return "";
}

function when(start, delta) {
  if (delta === "" || !Number.isInteger(+delta) || delta < 0 || delta > 730)
    return "Проверьте дату";
  if (start) {
    const day = new Date(start + "T00:00:00Z");
    if (!Number.isNaN(day.getTime())) {
      day.setUTCDate(day.getUTCDate() + Number(delta));
      return day.toLocaleDateString("ru-RU", { timeZone: "UTC" });
    }
  }
  return !+delta ? "В начале расчёта" : "+ " + delta + " дн.";
}
export function TaxPlan({ terms: t }) {
  const rows = t.tax_flows || [];
  return (
    <div className="taxPlan">
      <p>Доля в копилку · {number.format(t.share)}%</p>
      {rows.length ? (
        <details>
          <summary>Операции по копилке · {rows.length}</summary>
          <ol>
            {rows.map((row, i) => (
              <li key={i}>
                {when(t.start, row.offset)} · {kinds[row.kind]} ·{" "}
                {number.format(row.amount)} {t.currency}
              </li>
            ))}
          </ol>
        </details>
      ) : (
        <small>{emptyReserve}</small>
      )}
    </div>
  );
}

export default function TaskCashflow({ terms: t, change, issue, enabled }) {
  const rows = t.tax_flows || [];
  function edit(i, delta) {
    change(rows.map((item, j) => (j === i ? { ...item, ...delta } : item)));
  }
  function move(i) {
    const copy = [...rows];
    [copy[i - 1], copy[i]] = [copy[i], copy[i - 1]];
    change(copy);
  }
  return (
    <fieldset className="taskCash">
      <legend>Операции по налоговой копилке</legend>
      <p>
        {!rows.length ? emptyReserve + " " : ""}День 0 совпадает с датой
        расчёта. При регулярном задании без фиксированной даты отсчёт начинается
        заново при каждом запуске.
      </p>
      {rows.length > 0 && (
        <p>
          В пределах одного дня операции выполняются по порядку в списке. Банк
          может исключать часть поступлений.
        </p>
      )}
      {rows.map((r, i) => (
        <div
          key={i}
          className="taskMovement"
          role="group"
          aria-label={"Операция " + (i + 1)}
        >
          <label>
            Дней с начала
            <input
              type="number"
              min="0"
              max={t.days}
              step="1"
              required
              value={r.offset}
              onChange={(e) => edit(i, { offset: e.target.value })}
            />
            <small>{when(t.start, r.offset)}</small>
          </label>
          <label>
            Вид операции
            <select
              value={r.kind}
              onChange={(e) => edit(i, { kind: e.target.value })}
            >
              {Object.entries(kinds).map(([k, v]) => (
                <option value={k} key={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Сумма, {t.currency}
            <input
              type="number"
              step="0.01"
              min="0.01"
              required
              value={r.amount}
              onChange={(e) => edit(i, { amount: e.target.value })}
            />
          </label>
          <div className="movementActions">
            <button
              type="button"
              title="Сдвинуть выше"
              aria-label="Сдвинуть выше"
              disabled={i === 0}
              onClick={() => move(i)}
            >
              <ArrowUp size={17} />
            </button>
            <button
              type="button"
              title="Удалить операцию"
              aria-label="Удалить операцию"
              onClick={() => change(rows.filter((_, j) => i !== j))}
            >
              <Trash2 size={16} />
            </button>
          </div>
        </div>
      ))}
      {issue && (
        <p className="rsError" role="alert">
          {issue}
        </p>
      )}
      {enabled && rows.length < 366 && (
        <button
          type="button"
          className="link"
          onClick={() =>
            change([
              ...rows,
              { offset: rows.at(-1)?.offset ?? 0, kind: "sales", amount: "" },
            ])
          }
        >
          <Plus size={16} />
          Добавить операцию
        </button>
      )}
    </fieldset>
  );
}
