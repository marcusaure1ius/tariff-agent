// Synthetic statements only. No database, session or network.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Inbox from "../src/Inbox";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const stamp = 1798757700;
const base = {
  bank: "demo",
  kind: "document",
  at: stamp,
  title: "Учебный банк · редакция с 11.01.2027",
  body: "Для новых счетов в первые 60 дней различаются два диапазона.",
};
const source = {
  product: "savings",
  beforeUrl: "https://example.invalid/before.pdf",
  afterUrl: "https://example.invalid/after.pdf",
  effective: "2027-01-11",
};
function group(name, values) {
  return {
    name,
    rows: values.map(([before, after], i) => ({
      before,
      after,
      changed: before !== after,
      band: [
        "Меньше 10 тыс. ₽",
        "Больше 10 тыс. и меньше 1,5 млн ₽",
        "Больше 1,5 млн и меньше 10 млн ₽",
        "Свыше 10 млн ₽",
      ][i],
    })),
  };
}

const changed = {
  ...source,
  phase: "effective",
  scope: "Базовые ставки без надбавок. Границы уточняйте у банка.",
  changed: 2,
  total: 8,
  groups: [
    group("Первые 60 дней · новые счета", [
      ["6,7%", "Без начисления"],
      ["8,5%", "7%"],
      ["11,36%", "11,36%"],
      ["9,3%", "9,3%"],
    ]),
    group("С 61-го дня · все даты открытия", [
      ["Без начисления", "Без начисления"],
      ["3,15%", "3,15%"],
      ["4,35%", "4,35%"],
      ["6%", "6%"],
    ]),
  ],
};
const start = [
  { ...base, id: "a", edition: changed },
  {
    ...base,
    id: "b",
    at: stamp - 1500,
    title: "Учебный банк · нужна повторная проверка",
    body: "Источник не ответил.",
    partial: true,
    edition: { ...source, phase: "waiting" },
  },
  {
    ...base,
    id: "c",
    at: stamp - 2000,
    readAt: "earlier",
    title: "Сверка трёх пакетов",
    body: "Совпадение ставок везде.",
    edition: {
      ...source,
      phase: "published",
      scope: "Доход не рассчитывался.",
      changed: 0,
      total: 4,
      groups: [
        group("Стандарт", [
          ["0%", "0%"],
          ["2%", "2%"],
          ["3%", "3%"],
          ["4%", "4%"],
        ]),
      ],
    },
  },
  { ...base, id: "d", title: "Обычный документ", body: "Сборник от банка." },
];
function Example() {
  const [items, set] = useState(start);
  const inbox = {
    view: { items, unread: items.filter((i) => !i.readAt).length, limit: 100 },
    mark: (list, flag = true) =>
      set((old) =>
        old.map((row) =>
          list.some((r) => r.id === row.id)
            ? { ...row, readAt: flag ? "read" : null }
            : row,
        ),
      ),
  };
  return (
    <Context.Provider
      value={{ inbox, db: { banks: { demo: ["Учебный банк"] }, history: [] } }}
    >
      <main style={{ width: "100%", maxWidth: "1080px", margin: "auto" }}>
        <Inbox />
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
