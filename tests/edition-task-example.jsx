// Synthetic local view. No login, external sources or running jobs.
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { Context } from "../src/ui";
import Ask from "../src/Ask";
import TaskEditor, { editionTemplate, initial } from "../src/TaskEditor";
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
const db = {
  banks: {
    psb: ["ПСБ"],
    raif: ["Райффайзенбанк"],
    delo: ["Делобанк"],
    tbank: ["Т-Банк"],
    sber: ["Сбер"],
  },
};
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
  if (
    url === "/api/ask" &&
    JSON.parse(options.body).text.includes("на сайте Т-Банка")
  ) {
    return result({
      packageLookup: true,
      packageBank: "tbank",
      text: "Т-Банк · учебная копия пакета. Тест · платежи (строка 4) [1].",
      refs: [
        {
          n: 1,
          bank: "tbank",
          title: "Пакеты РКО",
          loc: "Страница банка",
          url: "https://example.invalid/tariffs",
          page: "e".repeat(32),
          date: "2026-12-30",
          plan: "Тест",
        },
      ],
      watch: {
        title: "Изменения на сайте · Тест · платежи",
        banks: ["tbank"],
        products: ["rko"],
        sources: ["sites"],
        query: "Тест · Платежи",
      },
    });
  }
  if (url === "/api/sources/pages/" + "e".repeat(32)) {
    return result({
      id: "e".repeat(32),
      bank: "tbank",
      first: "2026-12-30T12:00:00+03:00",
      last: "2026-12-30T12:00:00+03:00",
      title: "Учебные условия РКО",
      url: "https://example.invalid/tariffs",
      hash: "c".repeat(64),
      text: "Другой\n75 ₽\nТест\n65 ₽",
      packageTerms: [
        { plan: "Другой", service: "Платежи", line: 2, lines: ["75 ₽"] },
        { plan: "Тест", service: "Платежи", line: 4, lines: ["65 ₽"] },
      ],
    });
  }
  if (
    url === "/api/ask" &&
    JSON.parse(options.body).text.includes("овернайта")
  ) {
    const task = initial(
      "Следи за изменением минимальной суммы овернайта на сайте Сбера.",
    );
    return result({
      balanceLookup: "overnight",
      balanceBank: "sber",
      text: "Учебный ответ о минимумах.",
      minimumWatch: true,
      watch: {
        ...task,
        title: "Сбер · минимальная сумма овернайта",
        products: ["overnight"],
        sources: ["sites"],
        banks: ["sber"],
        query: "Без платной подписки",
        condition: { kind: "changed" },
        when: { ...task.when, kind: "event" },
      },
    });
  }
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
  const fromQuestion = saved?.collected?.at(-1)?.task;
  const night = fromQuestion?.products?.includes("overnight")
    ? fromQuestion
    : null;
  const [nightSeed, setNightSeed] = useState(null);
  React.useEffect(() => {
    if (night) setNightSeed(night);
  }, [night]);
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
          key={
            nightSeed?.condition?.fee
              ? "fee"
              : nightSeed
                ? "limits"
                : "editions"
          }
          seed={{ task: nightSeed || editionTemplate(editions) }}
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
        <button
          type="button"
          onClick={() => {
            const t = initial(
              "Следи за комиссией за переводы физлицам в Казани",
            );
            setNightSeed({
              ...t,
              products: ["rko"],
              sources: ["rates"],
              banks: ["raif"],
              area: "Казань",
              when: { ...t.when, kind: "event" },
              condition: {
                kind: "fee_above",
                threshold: "2.5",
                fee: {
                  service: "person",
                  plan: "Максимум",
                  monthly_rub: 800000,
                },
              },
            });
          }}
        >
          Пример шкалы
        </button>
        {chat && <Ask />}
        <output hidden>{JSON.stringify(saved)}</output>
      </main>
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<Example />);
