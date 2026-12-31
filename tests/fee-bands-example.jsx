import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { Changes, Rate } from "../src/Overview";
import { DailyFindings } from "../src/ChangeNotes";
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

const historical = {
  ...examples[0],
  eventKey: "test",
  date: "2026-12-28T09:10:00+03:00",
  kind: "Условия",
  attention: true,
  before: null,
  previous: "earlier",
  beforeLoc: "Стр. 5",
  impact: "Сверьте сумму переводов за месяц.",
  areas: [
    {
      region: "Казань",
      doc: "sample",
      row: "example",
      previous: "earlier",
      loc: "Стр. 6",
      beforeLoc: "Стр. 5",
    },
    {
      region: "Омск",
      doc: "sample",
      row: "two",
      previous: "earlier",
      loc: "Стр. 6",
      beforeLoc: "Стр. 5",
    },
  ],
  bandChanges: [
    { lower: 450000, upper: 1500000, before: 1, after: 1.75, deltaPp: "0.75" },
    { lower: 6000000, upper: null, before: 9.4, after: 9, deltaPp: "-0.4" },
  ],
  analysis: {
    impact: "Комиссия за часть переводов изменилась.",
    action: "Уточните объём.",
    scope: "ИП и ЮЛ",
    before: { doc: "earlier", loc: "Стр. 5" },
    after: { doc: "sample", loc: "Стр. 6" },
  },
};

function Example() {
  const [current, set] = useState(0);
  const db = {
    banks: { demo: ["Условный банк"] },
    services: { person: ["Переводы физлицам"] },
    docs: [],
    today: "2026-12-28",
    history: [historical],
  };
  return (
    <Context.Provider
      value={{
        db,
        data: db,
        show: ({ row }) => set(row),
        bankName: () => "Условный банк",
        close: () => set(null),
      }}
    >
      {examples.map((_, i) => (
        <button key={i} onClick={() => set(i)}>
          Пример {i + 1}
        </button>
      ))}
      <div className="testing">
        <Changes compact />
        <DailyFindings items={[historical]} />
      </div>
      {current != null && <Rate row={examples[current] || current} />}
    </Context.Provider>
  );
}
createRoot(document.querySelector("#root")).render(<Example />);
