// Synthetic local view. No login, external sources or running jobs.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Ask from "../src/Ask";
import TaskEditor, { editionTemplate } from "../src/TaskEditor";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";
import "../src/tasks.css";

const editions = {
  psb: {
    effective: "2027-01-11",
    packages: [],
    bounds: [10000, 1500000, 10000000],
    scope: "Учебные шкалы для новых и ранее открытых счетов.",
  },
  delo: {
    effective: "2027-01-01",
    packages: ["ДелоЛайт", "ДелоПро", "ДелоУльтра"],
    bounds: [50000000],
    scope: "Учебные ставки. Уточните дату договора и пакет при открытии.",
  },
};
const db = { banks: { psb: ["ПСБ"], delo: ["Делобанк"] } };
const list = {
  spaces: [{ id: "sample", edit: true, name: "Команда тестирования" }],
  skills: [],
  connectors: [],
  model: true,
  browser: true,
};
if (!crypto.randomUUID) crypto.randomUUID = () => "offline-task";
const collected = [];
window.fetch = async (url, options) => {
  const result = (body) => ({ ok: true, json: async () => body });
  if (url === "/api/ask")
    return result({
      balanceLookup: "savings",
      balanceBank: "psb",
      text: "Учебное сравнение двух сверенных редакций [1] и [2].",
      editionComparison: true,
      watch: editionTemplate(editions),
      refs: [1, 2].map((n) => ({
        n,
        bank: "psb",
        title: "Сборник " + n,
        url: "https://example.invalid/" + n + ".pdf",
        date: "2027-01-09",
        loc: "Стр. " + n,
        fragments: [{ loc: "Стр. " + n, text: "Учебная ставка " + n }],
      })),
    });
  if (url === "/api/tasks") {
    collected.push(JSON.parse(options.body));
    return result({ id: "a".repeat(32), status: "draft" });
  }
  if (!url.startsWith("/api/comparison-groups"))
    throw Error("unexpected operation");
  return result({ groups: [], teams: [] });
};

function Example() {
  const [saved, store] = useState(null);
  const [chat, open] = useState(false);
  return (
    <Context.Provider
      value={{
        db: { ...db, account: {}, history: [] },
        close: () => open(false),
        go: (path) => store({ path, collected }),
        bankName: (k) => db.banks[k][0],
      }}
    >
      <main className="tasks" style={{ maxWidth: 900, padding: 8 }}>
        <TaskEditor
          seed={{ task: editionTemplate(editions) }}
          team=""
          groups={[]}
          editions={editions}
          list={list}
          busy={false}
          cancel={() => {}}
          save={store}
        />
        <button type="button" onClick={() => open(true)}>
          Открыть пример чата
        </button>
        {chat && <Ask />}
        <output hidden>{JSON.stringify(saved)}</output>
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
