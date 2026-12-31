// A local assignment report without an application server or live source.
import React from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { Delivered } from "../src/Tasks";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";
import "../src/tasks.css";

const story = (title, n, found = true) => ({
  title,
  bank: "sber",
  kind: "news",
  text: "Проверьте дату действия и условия в сборнике.",
  url: "https://example.invalid/press/" + n,
  newPublication: found,
  date: n === 1 ? "2026-12-15" : n === 2 ? "" : "2026-12-30",
  location: "Пресс-центр",
});
const items = [
  story("Изменения в тарифах", 1),
  story("Условия для предпринимателей", 2),
  story("Дополнение к тарифному пакету", 3),
  story("Уже знакомая публикация", 4, false),
];
const mock = (old = false) => ({
  outputs: [
    {
      tool: "news",
      items: old ? [items[3]] : items,
      newPublications: old ? 0 : 3,
      count: old ? 1 : 28,
    },
    {
      tool: "rates",
      items: [
        {
          kind: "rate",
          bank: "sber",
          title: "Ведение счёта",
          text: "Проверено по документу",
          date: "2026-12-01",
          newPublication: true,
        },
      ],
    },
  ],
  report: {
    title: old
      ? "Новых публикаций нет."
      : "В выборке 28 публикаций. Три появились после прошлой проверки.",
    highlights: [
      { step: 1, item: 0 },
      { step: 2, item: 0 },
    ],
    action: "Проверьте первоисточник.",
  },
});
window.fetch = async (url) => {
  if (!url.startsWith("/api/research/")) throw Error("Unexpected call");
  const result = mock(url.endsWith("seen"));
  result.id = url.split("/").pop();
  if (result.id.startsWith("active-")) {
    const price = (number) => ({
      kind: "rate",
      bank: "sber",
      title: "Платёж в другой банк",
      url: "https://example.invalid/fees/" + number,
      date: "2026-12-31",
      text: "Пакет " + number + " · Москва · 25 ₽",
      rateChange: {
        kind: number === 2 ? "terms" : number === 3 ? "new" : "price",
        before:
          number === 3
            ? null
            : {
                doc: "c".repeat(32),
                value: number === 2 ? "25 ₽" : "20 ₽",
                location: "Стр. 19",
              },
        after: { doc: "d".repeat(32), value: "25 ₽", location: "Стр. 42" },
      },
    });
    const rates = Array.from({ length: 15 }, (_, i) => price(i + 1));
    result.outputs[1] = {
      tool: "rates",
      items: rates.slice(0, 12),
      rateMore: rates.slice(12),
      count: 38,
      rateChanges: 15,
      missingRates: 2,
      unconfirmedBanks: ["sber2"],
    };
    result.outputs.push({
      tool: "documents",
      items: [
        {
          ...price(16),
          warning: true,
          title: "Предварительный расчёт",
        },
        { ...price(17), kind: "fragment", title: "Другой фрагмент" },
        {
          ...price(18),
          rateChange: {
            ...price(18).rateChange,
            after: { value: "25 ₽", doc: "../invalid", location: "Стр. 1" },
          },
        },
      ],
    });
    result.report.title = "Действующие условия РКО";
  }
  if (result.id.startsWith("rko-")) {
    const revision = (i) => ({
      bank: "sber",
      kind: i % 2 ? "scheduled" : "change",
      title: "Перевод физлицам · " + i,
      text: "Казань · 1,8 % → 1,9 %",
      url: "https://example.invalid/book/" + i,
      effective: "2027-01-01",
      date: "2027-01-01",
      newTransition: true,
      addedRegions: i === 1 ? ["Казань", "Омск"] : ["Казань"],
      analysis: {
        impact: "Комиссия выросла на 0,1 п. п.",
        action: "Сверить условия.",
        before: { doc: "a".repeat(32), loc: "Стр. 5" },
        after: { doc: "b".repeat(32), loc: "Стр. 8" },
      },
    });
    const all = Array.from({ length: 14 }, (_, i) => revision(i + 1));
    result.outputs.unshift({
      tool: "changes",
      items: all.slice(0, 12),
      transitionMore: all.slice(12),
      newTransitions: 14,
      count: 43,
      unverifiedTransitions: 2,
    });
    result.report = {
      title: "История изменений РКО",
      highlights: [
        { step: 1, item: 0 },
        { step: 2, item: 0 },
      ],
      action: "Проверьте даты в документах.",
    };
  }
  if (result.id.startsWith("quote")) {
    const item = {
      bank: "sber",
      title: "Овернайт для бизнеса",
      kind: "quote",
      comparable: true,
      text: "Условия зависят от суммы и даты размещения.",
      url: "https://example.invalid/term/1",
      date: "2026-12-30",
      quoteChange: {
        currency: "RUB",
        fields: ["income", "rate", "rank"],
        before: { income: "1064.05", rate: "10.5", rank: 2 },
        after: { income: "1115.25", rate: "11.000", rank: 1 },
      },
    };
    const opposite = {
      ...item,
      title: "Новый вариант",
      url: "https://example.invalid/term/2",
      quoteChange: {
        currency: "CNY",
        fields: ["offer"],
        before: null,
        after: { rate: null, low: "7", high: "8.05", income: "1240" },
      },
    };
    const deposit = {
      ...item,
      title: "Резерв для налогов",
      url: "https://example.invalid/term/3",
      quoteChange: {
        fields: ["reserve"],
        currency: "RUB",
        before: { reserve: "0.00" },
        after: { reserve: "785621203900.15" },
      },
    };
    const estimate = {
      ...item,
      comparable: false,
      kind: "estimate",
      title: "С сайта",
      url: "https://example.invalid/term/4",
    };
    const unchanged = { ...item, quoteChange: null, title: "Без изменений" };
    result.outputs.unshift({
      tool: "placement",
      quoteChanges: 3,
      count: 5,
      items: [item, opposite, deposit, estimate, unchanged],
    });
    if (result.id === "quote-bulk") {
      const entries = Array.from({ length: 20 }, (_, j) => ({
        ...item,
        title: "Вариант " + (j + 1),
        url: "https://example.invalid/term/" + (j + 1),
      }));
      result.outputs[0] = {
        tool: "placement",
        items: entries.slice(0, 12),
        count: 20,
        quoteChanges: 20,
        quoteMore: entries.slice(12),
        unconfirmedBanks: ["sber"],
      };
    }
    result.report.title = "Сопоставимые условия для сценария";
    result.report.highlights = [
      { step: 1, item: 0 },
      { step: 1, item: 4 },
    ];
  }
  if (url.endsWith("many")) {
    const list = result.outputs[0];
    list.items = Array.from({ length: 12 }, (_, j) =>
      story("Публикация " + (j + 1), j + 1),
    );
    list.newPublications = 17;
    result.report.title = "В выборке 28 публикаций.";
  }
  return { ok: true, status: 200, json: async () => result };
};
const db = { banks: { sber: ["Сбер"] } };
const bankName = (name) => (name === "sber2" ? "Второй банк" : "Сбер");

function Example() {
  return (
    <Context.Provider value={{ db, bankName }}>
      <main
        className="tasks"
        style={{ width: "100%", maxWidth: 950, margin: "0 auto" }}
      >
        {["brief", "report", "table", "seen", "many"].map((mode) => (
          <article className="taskSurface" key={mode} data-mode={mode}>
            <h2>Новости бизнеса</h2>
            <Delivered
              team={mode === "table" ? "rko" : null}
              format={mode === "seen" || mode === "many" ? "report" : mode}
              run={{
                status: "done",
                studies: [{ study: mode, product: "rko", status: "done" }],
              }}
            />
          </article>
        ))}
        {["brief", "report", "table", "bulk"].map((kind) => (
          <article
            className="taskSurface"
            key={kind}
            data-mode={"quote-" + kind}
          >
            <h2>Результат задания</h2>
            <Delivered
              team={null}
              format={kind === "bulk" ? "report" : kind}
              run={{
                status: "done",
                studies: [
                  {
                    study: "quote-" + kind,
                    product: "overnight",
                    status: "done",
                  },
                ],
              }}
            />
          </article>
        ))}
        {["brief", "report", "table"].map((kind) => (
          <article
            className="taskSurface"
            key={"active-" + kind}
            data-mode={"active-" + kind}
          >
            <h2>Условия на сегодня</h2>
            <Delivered
              team={null}
              format={kind}
              run={{
                status: "done",
                studies: [
                  { study: "active-" + kind, product: "rko", status: "done" },
                ],
              }}
            />
          </article>
        ))}
        {["brief", "report", "table"].map((kind) => (
          <article
            className="taskSurface"
            key={"rko" + kind}
            data-mode={"rko-" + kind}
          >
            <h2>Результат задания</h2>
            <Delivered
              team={null}
              format={kind}
              run={{
                status: "done",
                studies: [
                  { study: "rko-" + kind, product: "rko", status: "done" },
                ],
              }}
            />
          </article>
        ))}
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
