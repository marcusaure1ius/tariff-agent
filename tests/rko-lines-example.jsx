import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { PageContents } from "../src/OfficialPages";
import { Evidence } from "../src/Research";
import { Context } from "../src/ui";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";
const a = ["До 250 000 ₽", "Свыше — 50 ₽ за каждые 100 000 ₽"];
const b = [
  "1,7% + 89 ₽ — до 400 000 ₽",
  "4% + 89 ₽ — до 900 000 ₽",
  "10% + 89 ₽ — от 900 000 ₽",
];
const n = Array.from(
  { length: 60 },
  (_, i) => "Пример из учебной редакции " + i,
);
const text = ["Первый пакет", ...a, ...n, "Второй пакет", ...b, ...n].join(
  "\n",
);
const sample = {
  text,
  clipped: true,
  hash: "a".repeat(64),
  packageTerms: [
    { plan: "Тестовый", service: "Переводы физлицам", line: 2, lines: a },
    {
      plan: "Профессиональный",
      service: "Переводы физлицам по номеру карты и снятие наличных",
      line: 65,
      lines: b,
    },
  ],
};
const evidence = {
  kind: "site",
  bank: "demo",
  page: "8".repeat(32),
  observedAt: 1798700000,
  title: "Профессиональный · Снятие (строки 65–67)",
  text: b.join(" · "),
  url: "https://example.invalid/tariffs",
  location: "На сайте банка",
};
function Example() {
  const [panel, show] = useState(null);
  const [empty, setEmpty] = useState(false);
  return (
    <main
      className="pageVersion"
      style={{ padding: 12, maxWidth: 560, minWidth: 0 }}
    >
      <button type="button" onClick={() => setEmpty(!empty)}>
        Переключить редакцию
      </button>
      <Context.Provider
        value={{ db: { banks: { demo: ["Тестовый банк"] } }, show }}
      >
        <Evidence item={{ ...evidence, packagePlan: "Профессиональный" }} />
        <Evidence
          item={{
            ...evidence,
            title: "Изменение на странице",
            text: "Ранее сумма была другой.",
          }}
        />
        <output hidden>{JSON.stringify(panel)}</output>
      </Context.Provider>
      <PageContents
        initialPlan={panel?.initialPlan}
        key={String(empty) + String(panel?.initialPlan)}
        page={
          empty
            ? { text: "Без проверенного блока", hash: "b".repeat(64) }
            : sample
        }
      />
    </main>
  );
}
createRoot(document.querySelector("#root")).render(<Example />);
