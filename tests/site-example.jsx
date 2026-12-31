// Two unrelated text pages and a synthetic market update. No server or user session.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Sites from "../src/SiteChanges";
import Ask from "../src/Ask";
import { PublicTerms } from "../src/PlacementDesk";
import { PagePanel } from "../src/OfficialPages";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";
const id = "8".repeat(32),
  previous = "5".repeat(32);
const base = {
  id,
  title: "Депозиты для бизнеса",
  bank: "demo",
  region: "",
  segment: "",
  url: "https://example.invalid/demo",
  first: "2026-12-04T12:30:00+03:00",
  last: "2026-12-05T12:30:00+03:00",
  previousDate: "2026-12-03T12:30:00+03:00",
  hash: "a".repeat(64),
  text: "Копия страницы депозитов",
  added: ["11,25%"],
  removed: ["11,32%"],
  previous,
};

base.termChanges = [
  {
    plan: "Универсальный",
    start: 14,
    end: 44,
    before: "12,03%",
    after: "11,02%",
  },
  {
    plan: "Универсальный+",
    start: 14,
    end: 44,
    before: "11,02%",
    after: "12,03%",
  },
  {
    plan: "Универсальный+",
    start: 45,
    end: 89,
    before: "11,32%",
    after: "11,25%",
  },
];
const old = {
  ...base,
  id: previous,
  hash: "7".repeat(64),
  text: "Учебный пример 11,02%",
  termChanges: [],
  added: [],
  removed: [],
  previous: "3".repeat(32),
  clipped: false,
  previousClipped: true,
  previousTitle: "Вклады",
  previousDate: "2026-12-02T12:30:00+03:00",
  sameText: true,
  first: base.previousDate,
  last: base.previousDate,
};
const entry = {
  id: "d".repeat(64),
  kind: "site",
  title: "Депозит «Универсальный» · 14–44 дня",
  body: "12,03% → 11,02% годовых. Ещё 2 изменения.",
  termChanges: base.termChanges,
  previous,
  bank: "demo",
  url: base.url,
  page: id,
  at: Date.parse(base.first) / 1000,
};
const amountId = "a".repeat(32);
const amountPage = {
  ...base,
  id: amountId,
  title: "Учебная таблица ставок",
  clipped: true,
  termChanges: [
    {
      plan: "айДепозит",
      start: 4,
      end: 30,
      minimum: 500000,
      maximum: 1000000,
      amountRange: "500 тыс. – 1 млн ₽",
      before: "8,71%",
      after: "8,76%",
    },
    {
      plan: "айДепозит",
      start: 4,
      end: 30,
      minimum: 1000000,
      maximum: 10000000,
      amountRange: "1–10 млн ₽",
      before: "8,84%",
      after: "8,87%",
    },
    {
      plan: "айДепозит",
      start: 31,
      end: 90,
      minimum: 1000000,
      maximum: 10000000,
      amountRange: "1–10 млн ₽",
      before: "9,14%",
      after: "9,27%",
    },
  ],
};
const db = { banks: { demo: ["Тестовый банк"] }, history: [] };
window.fetch = async (r, options) => {
  if (r === "/api/ask" && options.method === "POST") {
    const { text } = JSON.parse(options.body);
    if (text.includes("накопительному счёту"))
      return {
        ok: true,
        json: async () => ({
          text: "Учебный счёт. Дата начала действия не установлена. [1]",
          balanceLookup: "savings",
          balanceBank: "demo",
          refs: [
            {
              n: 1,
              bank: "demo",
              url: "https://example.invalid/terms.pdf",
              title: "Приложение об остатке",
              loc: "Стр. 1, Стр. 2",
              date: "2026-12-20",
              fragments: [
                {
                  loc: "Стр. 1",
                  text: "Таблица входящих остатков\nУсловие взято из учебного документа.",
                },
                {
                  loc: "Стр. 2",
                  text: "<em>Сноска</em> " + "годовых".repeat(35),
                  shortened: true,
                },
              ],
            },
          ],
        }),
      };
    if (text.includes("налоговая копилка"))
      return {
        ok: true,
        json: async () => ({
          text: "Учебный пример. Отчисления зависят от предстоящих платежей. [1] [2]",
          balanceLookup: "tax",
          balanceBank: "demo",
          refs: [
            {
              n: 1,
              bank: "demo",
              url: base.url,
              title: "Как работает копилка",
              loc: "На сайте банка",
              page: id,
              date: "2026-12-20",
            },
            {
              n: 2,
              bank: "demo",
              url: "https://example.invalid/terms.pdf",
              title: "Правила копилки",
              loc: "Стр. 2",
              date: "2026-12-20",
            },
          ],
        }),
      };
    const office = text.includes("Иркутске");
    const byAmount = text.includes("айДепозиту") && text.includes("750 тыс.");
    if (!office && !byAmount && !text.includes("Универсальному+"))
      throw new Error("unexpected question");
    return {
      ok: true,
      json: async () => ({
        text: byAmount
          ? "Учебная сумма · 750 000 ₽ на 30 дней. Диапазон от 500 тысяч до миллиона. [1]"
          : office
            ? "Иркутск. Учебное время приёма до 20:20. [1]"
            : "Учебный пример · 30 дней (интервал 14–44 дня). «Универсальный+» — 11,02% годовых. В расчёт дохода и рейтинг не входит. [1]",
        depositLookup: true,
        depositBank: "demo",
        refs: [
          {
            n: 1,
            bank: "demo",
            url: office ? "https://example.invalid/sheet.pdf" : base.url,
            title: byAmount
              ? "айДепозит · ставки по суммам и срокам"
              : office
                ? "Срок подачи заявки"
                : "Ставки по срокам депозита",
            date: base.first.slice(0, 10),
            loc: office ? "Стр. 1" : "На сайте банка",
            page: office ? undefined : id,
          },
        ],
      }),
    };
  }
  const key = String(r).replace("/api/sources/pages/", "");
  if (key === amountId) return { ok: true, json: async () => amountPage };
  if (key === old.previous) {
    return {
      ok: true,
      json: async () => ({
        ...old,
        id: old.previous,
        previous: "1".repeat(32),
        title: old.previousTitle,
        clipped: true,
        sameText: false,
        previousUnavailable: true,
      }),
    };
  }
  if (![id, previous].includes(key)) throw new Error("unexpected request");
  return { ok: true, json: async () => (key === id ? base : old) };
};

db.siteChanges = [
  entry,
  {
    ...entry,
    id: "amount-change",
    title: "айДепозит",
    body: "8,71% → 8,76% годовых",
    termChanges: amountPage.termChanges,
    page: amountId,
  },
];
db.siteTotal = 2;
const notice = {
  title: "Срочный депозит по согласованной заявке",
  summary: "Учебный пример для предпринимателей и юридических лиц.",
  action: "Уточните ставку в банке.",
  observed: "2026-12-30T10:30:00+03:00",
  bank: "demo",
  bankName: "Тестовый банк",
  proof: [],
  submissionTimes: [
    {
      cities: [
        "Санкт-Петербург",
        "Москва",
        "Орел",
        "Железногорск",
        "Нижний Новгород",
      ],
      digital: "17:30",
      paper: "14:10",
    },
    {
      cities: ["Иркутск", "Красноярск", "Абакан"],
      digital: "21:40",
      paper: "18:00",
    },
  ],
};
function Fixture() {
  const [panel, show] = useState(null),
    [compact, display] = useState(true),
    [path, navigate] = useState("");
  return (
    <Context.Provider
      value={{
        db,
        show,
        close: () => show(null),
        go: (s, b) => {
          if (s === "sources") navigate(s + "/" + b);
          else display(s !== "history?tab=sites");
        },
        bankName: (b) => db.banks[b][0],
      }}
    >
      <main style={{ maxWidth: 990, padding: 8 }}>
        {compact ? <Sites compact /> : <Sites />}
        <PublicTerms compact notice={notice} />
        <PublicTerms
          compact
          notice={{
            title: "Учебный овернайт",
            summary: "Время размещения зависит от филиала.",
            conditions: [
              {
                heading: "Филиал",
                text: "Проверочный пример для отделения с особым временем расчёта.",
              },
              {
                heading: "Сумма",
                text: "Согласованная доля доступного остатка.",
              },
            ],
            editionNote: "В реестре и в тексте документа указаны разные даты.",
            action: "Проверьте индивидуальные условия.",
            observed: notice.observed,
            proof: [],
          }}
        />
        <button onClick={() => show({ type: "ask" })}>Задать вопрос</button>
        {path && <p>{path}</p>}
        {panel?.type === "ask" && <Ask />}
        {panel?.type === "official" && <PagePanel {...panel} />}
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Fixture />);
