import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { Monitor, RuntimePanel } from "../src/Monitoring";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const since = "2026-12-31T18:00:00+03:00";
const group = { total: 20, fresh: 8 };
const db = {
  desk: {
    asOf: since,
    tariffs: group,
    news: group,
    feeds: { total: 3, fresh: 0 },
    banks: 5,
    confirmed: 12,
    revisions: 10,
    newArticles: 5,
  },
  review: { total: 1 },
  banks: { sample: ["Банк из примера"] },
  job: {
    id: "old",
    target: "all",
    keys: ["x", "y"],
    done: ["x"],
    stage: "Предыдущая загрузка",
    updated: since,
  },
  running: true,
  monitoring: { next: null, runs: [] },
  budget: { spent: 0, limit: 500, reserved: 0 },
  pending: 0,
};
const sweep = {
  completed: 8,
  total: 23,
  seconds: 1560,
  previous: { seconds: 3660, partial: true },
  roster: {
    read: 41,
    errors: 2,
    deferred: 1,
    missing: 3,
    total: 47,
    attempted: 43,
  },
};
const current = {
  running: true,
  stage: "Сбор документов",
  checkpoint: ["new", "running", 8, 0],
  processor: { state: "late" },
  agent: "ready",
  pending: [
    {
      key: "sample",
      phase: "collecting",
      since,
      detail: { kind: "file", step: 7, transport: "Chromium", seconds: 34 },
    },
  ],
  sweep,
};
const examples = [
  ["Сбор", current],
  [
    "Первые секунды",
    { ...current, sweep: { seconds: 4, total: 23, completed: 0 } },
  ],
  [
    "Подведение итогов",
    {
      ...current,
      pending: [],
      stage: "Разбор полученных условий",
      sweep: { ...sweep, completed: 23, previous: null },
    },
  ],
  ["Старая версия", { ...current, sweep: null }],
  ["Нет связи", { ...current, error: true }],
  ["Завершено", { ...current, running: false }],
  [
    "Частичный архив",
    {
      ...current,
      sweep: {
        total: 23,
        completed: 2,
        roster: null,
        seconds: null,
        previous: null,
      },
    },
  ],
];
function Example() {
  const [index, choose] = useState(0),
    [open, select] = useState(false);
  return (
    <Context.Provider
      value={{
        db,
        activity: examples[index][1],
        go: () => {},
        show: () => select(true),
        close: () => select(false),
      }}
    >
      {examples.map(([name], i) => (
        <button key={name} onClick={() => choose(i)}>
          {name}
        </button>
      ))}
      <Monitor />
      {open && <RuntimePanel />}
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
