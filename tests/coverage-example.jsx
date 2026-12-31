// A synthetic placement desk. All responses are in memory. No app server or login.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { Savings, CoveragePanel } from "../src/Savings";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const asOf = "2026-12-31T15:27:00+03:00";
const banks = {
  east: ["Банк Восток"],
  north: ["Север-Банк"],
  lake: ["Озёрный"],
  market: ["Торговый банк"],
};
const states = {
  verified: "Условия подтверждены",
  review: "Нужна сверка",
  partial: "Часть источников недоступна",
  failed: "Ошибка проверки",
  individual: "Индивидуальная ставка",
  unknown: "Источник не найден",
  absent: "Продукта нет",
  stale: "Данные устарели",
};
const grid = [
  ["verified", "review", "verified", "partial", "unknown"],
  ["verified", "individual", "failed", "unknown", "unknown"],
  ["verified", "stale", "review", "verified", "absent"],
  ["verified", "unknown", "verified", "failed", "unknown"],
];
const items = grid.flatMap((list, i) =>
  list.map((status, j) => {
    const bank = Object.keys(banks)[i],
      product = ["rko", "savings", "deposit", "overnight", "tax"][j];
    const checkedAt =
      status === "unknown"
        ? null
        : status === "stale"
          ? "2025-12-30T23:15:00Z"
          : asOf;
    return {
      bank,
      bankName: banks[bank][0],
      product,
      status,
      checkedAt,
      complete: ["verified", "individual", "absent"].includes(status),
      comparable:
        status === "verified" && !(bank === "market" && product === "deposit"),
      terms: status === "verified" ? 3 : 0,
      proof: [],
      materials: [],
      candidates: [],
      sources: checkedAt
        ? (status === "partial"
            ? ["ok", "error"]
            : [status === "failed" ? "error" : "ok"]
          ).map((state, n) => ({
            url: "https://example.invalid/" + n,
            at: asOf,
            state,
            title: "Проверка источника " + (n + 1),
          }))
        : [],
      reason: states[status],
      notice: ["partial", "review"].includes(status)
        ? {
            title: "Автоматическое размещение",
            summary: "Учебные условия без ставки.",
            proof: [],
            observed: asOf,
            action: "Нужны параметры соглашения.",
          }
        : null,
      archive:
        bank === "north" && status === "failed"
          ? { title: "Архивная публикация" }
          : null,
    };
  }),
);
const db = { banks, today: asOf.slice(0, 10) };
window.fetch = async (url) => {
  if (url === "/api/placements")
    return {
      ok: true,
      json: async () => ({ asOf, states, items, profiles: [] }),
    };
  if (url === "/api/comparison-groups")
    return { ok: true, json: async () => ({ teams: [], groups: [] }) };
  if (url === "/api/placements/compare")
    return {
      ok: false,
      json: async () => ({ detail: "Доступна только учебная карта" }),
    };
  throw new Error("Unexpected fixture request");
};

function Fixture() {
  const [panel, show] = useState(null);
  const [initialBank, open] = useState("");
  return (
    <Context.Provider
      value={{
        db,
        show,
        close: () => show(null),
        initialBank,
        bankName: (b) => banks[b][0],
      }}
    >
      <main style={{ maxWidth: 1100, padding: 8 }}>
        <Savings />
        {panel?.type === "coverage" && <CoveragePanel {...panel} />}
        <button onClick={() => open("north")}>Источники Севера</button>
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Fixture />);
