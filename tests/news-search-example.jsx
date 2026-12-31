// Synthetic Market Watch archive. All responses are local to this tab.
import React, { Suspense } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { News } from "../src/Overview";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const sample = {
  id: "origin",
  source: "Пресс-центр",
  url: "https://example.invalid/story",
  title: "Условия обслуживания",
  bank: "sber",
  directions: ["rko"],
  topic: "tariff",
  date: "2026-12-15",
  reason: "Изменение условий для бизнеса.",
};
const db = {
  today: "2026-12-31",
  banks: { sber: ["Сбер"], vtb: ["ВТБ"] },
  topics: {
    tariff: "Тарифы",
    product: "Продукты",
    market: "Рынок",
    ignore: "Вне темы",
  },
  categories: {},
  intelligence: { highlights: [] },
};
const data = { news: [sample], newsCount: 1 };
window.fetch = async (path) => {
  if (!path.startsWith("/api/news?")) throw Error("Unknown local request");
  const params = new URLSearchParams(path.split("?")[1]);
  const q = params.get("q");
  const all = params.get("topic") === "all",
    more = params.get("after");
  const value = (body) => ({ ok: true, status: 200, json: async () => body });
  if (q === "пусто")
    return value({
      items: [],
      total: 0,
      search: { beforeFilters: 0, excluded: {} },
    });
  if (q === "старая версия") return value({ items: [sample], total: 1 });
  if (q === "задержка") await new Promise((r) => setTimeout(r, 100));
  const rows = [
    {
      ...sample,
      id: "t1",
      matchedField: "title",
      title: "Изменения в тарифах",
    },
    {
      ...sample,
      id: "t2",
      matchedField: "summary",
      title: "Тарифы пакета",
      summary: "Изменения в тарифах за декабрь.",
    },
  ];
  if (!all)
    return value({
      items: [],
      total: 0,
      search: { beforeFilters: 2, excluded: { topic: 2 } },
    });
  if (q === "задержка") rows[0].title = "Запоздалый ответ";
  return value({
    items: [rows[more ? 1 : 0]],
    total: 2,
    more: more ? null : "a".repeat(64),
    search: { beforeFilters: 2, excluded: {} },
  });
};
createRoot(document.getElementById("root")).render(
  <Context.Provider
    value={{ db, data, go: () => {}, bankName: (id) => db.banks[id][0] }}
  >
    <main
      style={{ width: "100%", maxWidth: 1100, margin: "0 auto", padding: 8 }}
    >
      <Suspense fallback={null}>
        <News />
      </Suspense>
    </main>
  </Context.Provider>,
);
