// Two unrelated text pages and a synthetic market update. No server or user session.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Sites from "../src/SiteChanges";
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
const db = { banks: { demo: ["Тестовый банк"] }, history: [] };
window.fetch = async (r) => {
  const key = String(r).replace("/api/sources/pages/", "");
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

db.siteChanges = [entry];
db.siteTotal = 1;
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
    [compact, display] = useState(true);
  return (
    <Context.Provider
      value={{
        db,
        show,
        close: () => show(null),
        go: (s) => display(s !== "history?tab=sites"),
        bankName: (b) => db.banks[b][0],
      }}
    >
      <main style={{ maxWidth: 990, padding: 8 }}>
        {compact ? <Sites compact /> : <Sites />}
        <PublicTerms compact notice={notice} />
        {panel?.type === "official" && <PagePanel {...panel} />}
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Fixture />);
