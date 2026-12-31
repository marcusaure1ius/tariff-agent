import React, { useState, useRef } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { dayLabel, date, useApp } from "./ui";

const fmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
export const number = (x) => (x == null ? "—" : fmt.format(Number(x)));
export const rub = (x) => (x == null ? "—" : number(x) + " ₽");
export const percent = (x) =>
  x == null ? "—" : (Number(x) > 0 ? "+" : "") + number(x) + " %";
export const diff = (x) =>
  x == null ? "—" : (Number(x) > 0 ? "+" : "") + rub(x);
const small = new Intl.NumberFormat("ru-RU", {
  notation: "compact",
  maximumFractionDigits: 1,
});
const chartWidth = 820,
  inset = 82,
  margin = 19,
  high = 20,
  low = 181;

function segment(rows, read, x, y) {
  let path = "",
    group = false;
  const points = [];
  rows.forEach((r, i) => {
    const n = read(r);
    if (n == null) {
      group = false;
      return;
    }
    path += (group ? " L" : " M") + x(i) + " " + y(Number(n));
    if (!group || rows.length < 45 || !rows[i + 1] || read(rows[i + 1]) == null)
      points.push([x(i), y(Number(n))]);
    group = true;
  });
  return (
    <>
      <path
        d={path}
        fill="none"
        stroke="currentColor"
        strokeWidth="2.5"
        vectorEffect="non-scaling-stroke"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      {points.map(([a, b], i) => (
        <circle
          key={i}
          cx={a}
          cy={b}
          r={rows.length > 50 ? 2.3 : 3.6}
          fill="currentColor"
        />
      ))}
    </>
  );
}

function Plot({ rows, at, lines, pick }) {
  const [hover, preview] = useState(null);
  const ref = useRef(null);
  const index = hover != null && hover < rows.length ? hover : at,
    here = rows[index];
  const ticks = lines.flatMap((l) =>
    rows
      .map(l.read)
      .filter((n) => n != null)
      .map(Number),
  );
  const a = Math.min(...ticks),
    b = Math.max(...ticks);
  const edge = Math.max((b - a) * 0.13, b === a ? Math.max(b * 0.1, 1) : 0.01);
  const bottom = Math.max(0, a - edge),
    top = b + edge;
  const span = chartWidth - inset - margin;
  const x = (i) =>
    inset + span * (rows.length === 1 ? 0.5 : i / (rows.length - 1));
  const y = (v) => low - ((v - bottom) / (top - bottom)) * (low - high);
  const marks = [
    ...new Set([0, Math.floor((rows.length - 1) / 2), rows.length - 1]),
  ];
  const locate = (e) => {
    const box = ref.current.getBoundingClientRect();
    const xPos = ((e.clientX - box.left) * chartWidth) / box.width;
    return Math.min(
      rows.length - 1,
      Math.max(0, Math.round(((xPos - inset) / span) * (rows.length - 1))),
    );
  };
  if (!ticks.length)
    return (
      <div className="ixNoPlot">
        <b>Нет сопоставимых значений за период</b>
        <span>
          Проверьте даты и условия подключения. В таблице ниже указаны причины
          по каждому банку.
        </span>
      </div>
    );
  return (
    <>
      <div className="ixLegend" role="status">
        <b>{dayLabel(here.day)}</b>
        {lines.map((line) => (
          <span key={line.label}>
            <i style={{ background: line.color }} />
            {line.label} <strong>{line.print(line.read(here))}</strong>
          </span>
        ))}
      </div>
      <div className="ixPlot">
        <svg
          ref={ref}
          role="img"
          aria-label={
            "Динамика с " +
            dayLabel(rows[0].day) +
            " по " +
            dayLabel(rows.at(-1).day) +
            ". Подробности доступны ниже в таблице по дням."
          }
          viewBox={"0 0 " + chartWidth + " 219"}
          onPointerLeave={() => preview(null)}
          onPointerMove={(e) => preview(locate(e))}
          onClick={(e) => {
            pick(rows[locate(e)].day);
            preview(null);
          }}
        >
          {[0, 1, 2, 3, 4].map((i) => {
            const n = bottom + ((top - bottom) * i) / 4;
            const m = y(n);
            return (
              <g key={i}>
                <line
                  x1={inset}
                  x2={chartWidth - margin}
                  y1={m}
                  y2={m}
                  stroke="#e8eaee"
                />
                <text x={inset - 12} y={m + 5} textAnchor="end">
                  {n > 99999 ? small.format(n) : number(n)}
                </text>
              </g>
            );
          })}
          {rows.map(
            (r, i) =>
              i > 0 &&
              rows[i - 1].observed &&
              r.observed &&
              Object.keys(rows[i - 1].values)
                .sort()
                .join() !== Object.keys(r.values).sort().join() && (
                <g key={r.day}>
                  <title>Изменился состав банков · {r.day}</title>
                  <path fill="#ac730a" d={"M" + (x(i) - 5) + " 8h10l-5 7z"} />
                </g>
              ),
          )}
          {lines.map(({ read, label, color }) => (
            <g key={label} style={{ color }}>
              {segment(rows, read, x, y)}
            </g>
          ))}
          <line
            x1={x(index)}
            x2={x(index)}
            y1={high}
            y2={low}
            stroke="#9296a0"
            strokeDasharray="4 4"
          />
          {lines.map(
            ({ read, label, color }) =>
              read(here) != null && (
                <circle
                  key={label}
                  cx={x(index)}
                  cy={y(Number(read(here)))}
                  r={5.5}
                  stroke="white"
                  strokeWidth={2}
                  fill={color}
                />
              ),
          )}
          {marks.map((i) => (
            <text
              key={i}
              x={x(i)}
              y={209}
              textAnchor={
                rows.length === 1
                  ? "middle"
                  : i === 0
                    ? "start"
                    : i === rows.length - 1
                      ? "end"
                      : "middle"
              }
            >
              {date(rows[i].day)}
            </text>
          ))}
        </svg>
      </div>
      <small>
        {rows.length === 1
          ? "В периоде один день. Для оценки динамики выберите несколько дат."
          : "Выберите точку для детализации. Разрыв означает отсутствие цены. Треугольник отмечает смену состава банков."}
      </small>
    </>
  );
}

export function CostHistory({ data, bank, pickBank, benchmark, pick }) {
  const { bankName } = useApp();
  const [metric, set] = useState("total");
  const rows = data.series,
    at = rows.findIndex((r) => r.day === data.selected.day);
  const names = { mean: "Среднее", median: "Медиана", best: "Минимум" };
  const labels = { total: "В месяц, ₽", index: "Индекс", rank: "Место" };
  const bankRead = (r) =>
    metric === "rank"
      ? Object.keys(r.values).length > 1
        ? r.ranks[bank]
        : null
      : r.values[bank]?.[metric];
  const lines = [
    {
      label: bankName(bank),
      read: bankRead,
      color: bank === "alfa" ? "#da3023" : "#6349b4",
      print: metric === "total" ? rub : number,
    },
  ];
  if (metric !== "rank") {
    const members = new Set(rows.flatMap((r) => r.market.components));
    lines.push(
      metric === "index"
        ? {
            label:
              members.size === 1
                ? "Один конкурент · " + bankName([...members][0])
                : "Рынок",
            read: (r) => r.market.index,
            color: "#28639c",
            print: number,
          }
        : {
            label: names[benchmark] || bankName(benchmark),
            read: (r) => r.benchmarks[benchmark]?.value,
            color: "#28639c",
            print: rub,
          },
    );
  }
  return (
    <section className="ixHistory">
      <div className="ixRow">
        <h3>Динамика</h3>
        <div className="ixMode" role="group" aria-label="Показатель графика">
          {Object.entries(labels).map(([k, text]) => (
            <button
              type="button"
              key={k}
              aria-pressed={k === metric}
              onClick={() => set(k)}
            >
              {text}
            </button>
          ))}
        </div>
        <select
          className="ixChoose"
          aria-label="Банк на графике"
          value={bank}
          onChange={(e) => pickBank(e.target.value)}
        >
          {data.members.map((b) => (
            <option key={b} value={b}>
              {bankName(b)}
            </option>
          ))}
        </select>
      </div>
      <Plot rows={rows} at={at} lines={lines} pick={pick} />
      <div className="ixDay">
        <button
          type="button"
          aria-label="Предыдущий день"
          onClick={() => pick(rows[at - 1].day)}
          disabled={at <= 0}
        >
          <ChevronLeft size={20} />
        </button>
        <select
          aria-label="Дата детализации"
          value={rows[at].day}
          onChange={(e) => pick(e.target.value)}
        >
          {rows.map((r) => (
            <option key={r.day} value={r.day}>
              {dayLabel(r.day)} ·{" "}
              {r.observed
                ? Object.keys(r.values).length + " из " + data.members.length
                : "нет наблюдения"}
            </option>
          ))}
        </select>
        <button
          type="button"
          aria-label="Следующий день"
          onClick={() => pick(rows[at + 1].day)}
          disabled={at >= rows.length - 1}
        >
          <ChevronRight size={20} />
        </button>
        <small>
          {rows[at].observed
            ? "Наблюдение · " + date(rows[at].observed, true) + " МСК"
            : "Источники на эту дату отсутствуют"}
        </small>
      </div>
      {rows.length > 1 && (
        <details className="ixDayList">
          <summary>Значения по дням</summary>
          <div className="ixScroll">
            <table>
              <thead>
                <tr>
                  <th>Дата</th>
                  {lines.map((l) => (
                    <th key={l.label}>{l.label}</th>
                  ))}
                  <th>Состав</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.day}>
                    <th>
                      <button
                        className="link"
                        type="button"
                        onClick={() => pick(r.day)}
                      >
                        {dayLabel(r.day)}
                      </button>
                    </th>
                    {lines.map((l) => (
                      <td key={l.label}>{l.print(l.read(r))}</td>
                    ))}
                    <td>
                      {Object.keys(r.values).length} из {data.members.length}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}
