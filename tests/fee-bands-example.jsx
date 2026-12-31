import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { Rate } from "../src/Overview";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";
import "../src/products.css";

const shared = {
  id: "example",
  bank: "demo",
  doc: "sample",
  loc: "Стр. 6",
  segment: "Все",
  region: "Казань",
  plan: "Опытный",
  service: "person",
  currency: "RUB",
  amount: null,
  approved: true,
  start: "2027-01-01",
  quote: "Учебная строка таблицы в PDF",
  unit: "%",
};
const examples = [
  {
    ...shared,
    auto: true,
    proof: {
      checked: ["pdf_grid"],
      digest: "abc",
      effective: { loc: "Стр. 1", quote: "С 01.01.2027" },
    },
    tiers: [
      { lower: 0, upper: 450000, percent: 0 },
      { lower: 450000, upper: 1500000, percent: 1.75 },
      { lower: 1500000, upper: 6000000, percent: 3 },
      { lower: 6000000, upper: null, percent: 9 },
    ],
    packagePrice: {
      kind: "progressive",
      caption: "До 450 000 ₽ в месяц без комиссии",
      details: ["Ставка применяется к части суммы перевода."],
    },
    supplements: [{ loc: "Стр. 7", quote: "Последняя ступень" }],
    footnotes: [{ loc: "Стр. 8", quote: "Как считать комиссию" }],
  },
  {
    ...shared,
    currency: "CNY",
    tiers: [
      {
        lower: 100,
        upper: 500,
        minimum: 3,
        maximum: 25,
        percent: 0.5,
        condition: "При подключённой подписке",
      },
      { lower: 500, upper: null, fixed: 5 },
    ],
  },
  { ...shared, amount: 0.25, tiers: [] },
];

function Example() {
  const [current, set] = useState(0);
  const db = {
    banks: { demo: ["Условный банк"] },
    services: { person: ["Переводы физлицам"] },
    docs: [],
    history: [],
  };
  return (
    <Context.Provider
      value={{ db, bankName: () => "Условный банк", close: () => set(null) }}
    >
      {examples.map((_, i) => (
        <button key={i} onClick={() => set(i)}>
          Пример {i + 1}
        </button>
      ))}
      {current != null && <Rate row={examples[current]} />}
    </Context.Provider>
  );
}
createRoot(document.querySelector("#root")).render(<Example />);
