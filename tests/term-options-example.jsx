import React from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { PublicTerms } from "../src/PlacementDesk";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const proof = [1, 11, 14, 15].map((i) => ({
  id: "a".repeat(32),
  kind: "book",
  title: "Учебный сборник",
  hash: "f".repeat(64),
  loc: "Стр. " + i,
  quote: "Выдержка из тестовой таблицы.",
  url: "https://example.invalid/terms",
  last: "2026-12-31T12:00:00+03:00",
}));
const bands = Array.from({ length: 12 }, (_, i) => ({
  first: i === 0 ? 3 : i * 30 + 1,
  last: i === 11 ? 364 : (i + 1) * 30,
  standard: i + 4 + ",80",
  withOption: i + 3 + ",80",
}));
const notice = {
  title: "Срочный депозит в рублях",
  summary: "Две шкалы ставок по сроку размещения.",
  proof,
  termBands: bands,
  bankPlans: ["Базовый", "Расширенный", "Другой", "Индивидуальный"],
  onClosure: "0,03",
  appliesFrom: "2026-08-05",
  observed: proof[0].last,
  action: "Для расчёта дохода проверьте условия договора.",
};

function Example() {
  return (
    <Context.Provider value={{ db: { banks: {} }, show: () => {} }}>
      <main
        style={{ width: "100%", maxWidth: 660, padding: 16, margin: "auto" }}
      >
        {[
          { days: 181, index: 6 },
          { note: "Выбран досрочный возврат." },
          { note: "Для суммы менее 1 000 ₽ ставка не указана." },
          undefined,
        ].map((bandSelection, i) => (
          <section key={i}>
            <PublicTerms compact notice={{ ...notice, bandSelection }} />
          </section>
        ))}
        <PublicTerms
          compact
          notice={{
            ...notice,
            termBands: undefined,
            title: "Накопительный счёт",
            summary: "Тестовый счёт для бизнеса.",
          }}
        />
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
