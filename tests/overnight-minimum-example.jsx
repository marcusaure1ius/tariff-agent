import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { OvernightMinimum } from "../src/OfficialPages";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const sample = {
  rows: [
    {
      label: "С платной подпиской",
      previous: "750 тыс. ₽",
      amount: "950 тыс. ₽",
    },
    { label: "Для остальных клиентов", amount: "12 млн ₽" },
  ],
  quotes: [
    "В этом примере минимум с подпиской составляет 950 тыс. ₽. Для остальных клиентов от 12 млн ₽.",
    "По краткосрочному депозиту для любого тарифа требуется более 12 млн ₽.",
  ],
  summary: "Срок от 1 до 6 дней. Сумму ровно 12 млн ₽ нужно уточнить у банка.",
  previousAt: "2026-12-10T15:30:00Z",
  previous: "first-edition",
  skipped: true,
};
function Example() {
  const [result, setResult] = useState(null);
  return (
    <div
      style={{ width: "100%", maxWidth: 560, margin: "0 auto", padding: 20 }}
    >
      <OvernightMinimum
        key={result || ""}
        value={
          result ? { pending: true, summary: "Идёт сверка разделов." } : sample
        }
        onOpen={setResult}
      />
      <output hidden>{result}</output>
    </div>
  );
}
createRoot(document.querySelector("#root")).render(<Example />);
