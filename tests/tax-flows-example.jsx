// Isolated editor. No sessions, network requests or background work.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import TaskEditor, { initial } from "../src/TaskEditor";
import { TaxPlan } from "../src/TaskCashflow";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";
import "../src/tasks.css";

if (!crypto.randomUUID) crypto.randomUUID = () => "offline-only";
const db = { banks: { tbank: ["Т-Банк"], sber: ["Сбер"] }, account: {} };
const list = {
  spaces: [{ id: "team", name: "Исследования", edit: true }],
  skills: [],
  connectors: [],
  browser: false,
  model: false,
};
function Editor() {
  const [saved, save] = useState(null);
  const task = initial("Рассчитай резерв для бизнеса");
  return (
    <Context.Provider value={{ db }}>
      <main className="tasks" style={{ maxWidth: 900, padding: 8 }}>
        <TaskEditor
          seed={{ task: { ...task, banks: ["tbank"], products: ["tax"] } }}
          team="team"
          groups={[]}
          editions={{}}
          list={list}
          busy={false}
          cancel={() => {}}
          save={save}
        />
        {saved && <TaxPlan terms={saved.task.terms} />}
        <output hidden>{JSON.stringify(saved)}</output>
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Editor />);
