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
const bankName = () => "Сбер";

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
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
