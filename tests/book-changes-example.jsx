import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Inbox from "../src/Inbox";
import { DocumentPanel } from "../src/Documents";
import "../src/styles.css";
import "../src/radar.css";
import "../src/workspace.css";
import "../src/products.css";

const before = "a".repeat(32),
  after = "b".repeat(32);
const text = (v, truncated = false) => ({ text: v, truncated });
const figures = (v) =>
  text(
    Array(4)
      .fill(v + " % от суммы перевода")
      .join("\n"),
  );
const doc = {
  id: after,
  previous: before,
  hash: "0".repeat(64),
  bank: "demo",
  kind: "pdf",
  active: true,
  date: "2026-12-20T18:00:00+03:00",
  title: "Условия для бизнеса",
  rows: [],
  changed: ["Стр. 1", "Стр. 6"],
  textChanges: {
    previous: before,
    current: after,
    previousAt: "2026-12-13T17:00:00+03:00",
    currentAt: "2026-12-20T18:00:00+03:00",
    total: 3,
    pages: [
      {
        loc: "Стр. 1",
        left: true,
        right: true,
        blocks: [
          {
            context: "Сборник",
            before: text("13 декабря"),
            after: text("20 декабря"),
          },
        ],
      },
      {
        loc: "Стр. 6",
        left: true,
        right: true,
        blocks: [
          {
            context:
              "Переводы в другие банки без открытия дополнительного счёта",
            before: figures("2,80"),
            after: figures("2,50"),
          },
        ],
      },
      {
        loc: "Стр. 8",
        left: false,
        right: true,
        blocks: [
          {
            context: "",
            before: text(""),
            after: text("<b>Название</b>" + "й".repeat(158), true),
          },
        ],
      },
    ],
  },
};
window.fetch = async (url) => {
  if (url !== "/api/state?view=document&doc=" + after + "&compare=true")
    throw Error("Неверная ссылка");
  return new Response(JSON.stringify(doc));
};
function Demo() {
  const [shown, show] = useState(null);
  const [read, mark] = useState(false);
  const [compact, toggle] = useState(true);
  const value = {
    bankName: () => "Учебный банк",
    db: {
      banks: { demo: ["Учебный банк"] },
      history: [],
      docs: [doc],
      compact,
    },
    close: () => show(null),
    show,
    inbox: {
      view: {
        unread: read ? 0 : 1,
        items: [
          {
            kind: "document",
            id: "demo1",
            readAt: read ? 3 : null,
            doc: after,
            at: 1797778800,
            bank: "demo",
            title: "Обновлён документ",
            body: doc.title,
          },
        ],
      },
      mark: async () => {
        mark(true);
        return true;
      },
    },
  };
  return (
    <Context.Provider value={value}>
      <button onClick={() => toggle(!compact)}>Сменить вид</button>
      <Inbox />
      {shown?.type === "doc" && <DocumentPanel id={shown.id} />}
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Demo />);
