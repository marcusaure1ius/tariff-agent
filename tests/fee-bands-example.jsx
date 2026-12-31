import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Ask from "../src/Ask";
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

const submissions = [];
window.fetch = async (url, options) => {
  const result = (body) => ({ ok: true, json: async () => body });
  if (url === "/api/ask") {
    const { text } = JSON.parse(options.body);
    if (text.startsWith("Ставка по депозиту")) {
      return result({
        depositLookup: true,
        depositBank: "demo",
        text: "В учебном сборнике две ставки [1].",
        refs: [
          {
            n: 1,
            title: "Сроки по депозиту",
            bank: "demo",
            url: "https://example.invalid/demo.pdf",
            loc: "Стр. 15, Стр. 14",
            date: "2026-12-30",
            file: text.includes("повреждён") ? "../bad" : "b".repeat(32),
            fragments: [
              { loc: "Стр. 15", text: "С опцией." },
              { loc: "Стр. 14", text: "Без опции." },
              { loc: "Стр. 14#примечание", text: "Другой блок." },
            ],
          },
        ],
      });
    }
    return result({
      transferLookup: true,
      transferBank: "demo",
      text: "По учебному сборнику в Казани ставка на часть суммы составляет 1,75 % [1].",
      transferScales: [
        {
          plan: "Опытный",
          tiers: examples[0].tiers,
          clause: "4.2",
          monthly: 800000,
          activeLower: 450000,
        },
      ],
      refs: [
        {
          n: 1,
          title: "Учебный сборник",
          bank: "demo",
          url: "https://example.invalid/t.pdf",
          loc: "Стр. 6",
          date: "2026-12-28",
          fragments: [{ loc: "Стр. 6", text: "Учебная тарифная шкала" }],
        },
      ],
      watch: {
        title: "Опытный · Казань · ставка выше 2,5 %",
        banks: ["demo"],
        area: "Казань",
        products: ["rko"],
        sources: ["rates"],
        when: { kind: "event", interval: 60 },
        condition: {
          kind: "fee_above",
          threshold: "2.5",
          fee: { service: "person", plan: "Опытный", monthly_rub: 800000 },
        },
      },
    });
  }
  if (url === "/api/tasks") {
    submissions.push(JSON.parse(options.body));
    return result({ id: "a".repeat(32), status: "draft" });
  }
  throw Error("unexpected action");
};

function Example() {
  const [current, set] = useState(0);
  const [output, saved] = useState(null);
  const db = {
    account: current === "ask" ? {} : null,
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
        go: (path) => saved({ path, submissions }),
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
      <button onClick={() => set("ask")}>Задать вопрос</button>
      <output hidden>{JSON.stringify(output)}</output>
      {current === "ask" ? (
        <Ask />
      ) : (
        current != null && <Rate row={examples[current] || current} />
      )}
    </Context.Provider>
  );
}
createRoot(document.querySelector("#root")).render(<Example />);
