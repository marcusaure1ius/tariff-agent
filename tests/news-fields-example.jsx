// Isolated editor. No sessions, network requests or background work.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import TaskEditor, { initial } from "../src/TaskEditor";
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
  const task = initial("Следи за предложениями банков");
  return (
    <Context.Provider value={{ db }}>
      <main className="tasks" style={{ maxWidth: 900, padding: 8 }}>
        <TaskEditor
          seed={{
            task: {
              ...task,
              banks: ["tbank"],
              products: ["tax"],
              sources: ["news"],
              newsFilter: { phrase: "Расчёт налога", topic: "innovation" },
              when: { ...task.when, kind: "event" },
              condition: { kind: "news" },
              steps: 1,
            },
          }}
          team="team"
          groups={[]}
          editions={{}}
          list={list}
          busy={false}
          cancel={() => {}}
          save={save}
        />
        <output hidden>{JSON.stringify(saved)}</output>
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Editor />);
