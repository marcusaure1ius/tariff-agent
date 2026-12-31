// Offline examples for the processor health, budget and review panels.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import { RuntimePanel } from "../src/Monitoring";
import { ExtractionPanel } from "../src/Review";
import { CheckResult } from "../src/SourceStatus";
import { SourceJournal } from "../src/SourceJournal";
import "../src/styles.css";
import "../src/workspace.css";
import "../src/radar.css";

const examples = [
  ["Нет доступа к модели", { provider: false }],
  ["Включено", {}],
  ["Нет расписания", { scheduler: false }],
  ["Без плановой обработки", { scheduled: 0 }],
  ["Задержка", {}],
  ["Весь лимит потрачен", {}],
  ["Пользователь", {}],
  ["Нет бюджета", { limit: 0 }],
  ["Агент без модели", {}],
  ["Пустая очередь", {}],
];
function Reading() {
  const url = "https://example.org/partial.pdf";
  const check = {
    count: 2,
    processingErrors: [[url, "PdfOcrPartial"]],
    freshness: { tariffs: { status: "partial", parseErrors: 1 } },
    attempts: [
      { state: "ok", kind: "file", url: "https://example.org/read.pdf" },
      {
        state: "parse_error",
        kind: "file",
        url,
        parseCode: "PdfOcrPartial",
        reason:
          "PDF прочитан частично. Осталось распознать страниц — 24. Отложено до следующей проверки — 24.",
      },
    ],
  };
  return (
    <section className="card" aria-label="Чтение PDF">
      <CheckResult check={check} />
      <SourceJournal check={check} />
    </section>
  );
}

function Example() {
  const [index, choose] = useState(0);
  const [open, select] = useState("runtime");
  const policy = {
    version: 1,
    provider: true,
    scheduler: true,
    scheduled: 240,
    manual: 24,
    limit: 500,
    ...examples[index][1],
  };
  const activity = {
    processor: { state: index === 4 ? "late" : "current", extraction: policy },
    running: false,
    agent: "local",
  };
  const db = {
    model: index !== 8,
    job: { target: "news" },
    lastExtraction:
      index === 1
        ? {
            at: "2027-01-04T09:37:20+03:00",
            before: 3,
            after: 1,
            held: 1,
            handled: 5,
            completed: 1,
            incomplete: 1,
            divided: 0,
            retries: 2,
            deferred: 1,
            obsolete: 0,
            added: 2,
            approved: 1,
            reason: "errors",
          }
        : null,
    account: { admin: index !== 6 },
    desk: { revisions: 12, newArticles: 9 },
    review: { total: 3 },
    monitoring: {
      enabled: policy.scheduler,
      next: policy.scheduler ? "2027-01-04T18:00:00+03:00" : null,
    },
    pending: index === 9 ? 0 : 14003,
    extractionQueue:
      index === 9
        ? {
            first: 0,
            retry: 0,
            stalled: 0,
            ready: 0,
            text: 0,
            pictures: 0,
            priority: 0,
          }
        : {
            first: 14000,
            retry: 2,
            stalled: 1,
            ready: 14002,
            text: 14001,
            pictures: 1,
            priority: 240,
          },
    budget: {
      spent: index === 5 ? 488 : 40,
      reserved: 12,
      limit: 500,
      enabled: true,
      stalled: index === 9 ? 0 : 1,
      groups: index === 9 ? 0 : 101,
      groupRows: 203,
    },
  };
  return (
    <Context.Provider
      value={{
        db,
        activity,
        close: () => select(""),
        show: (x) => select(x.type),
        go: () => {},
        submit: () => {
          throw Error("No requests are allowed");
        },
      }}
    >
      {examples.map(([key], i) => (
        <button
          key={key}
          onClick={() => {
            choose(i);
            select("runtime");
          }}
        >
          {key}
        </button>
      ))}
      <button onClick={() => select("pdf")}>Страницы документа</button>
      {open === "pdf" && <Reading />}
      {open === "runtime" && <RuntimePanel />}
      {open === "extraction" && <ExtractionPanel />}
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
