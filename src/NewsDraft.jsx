import React, { useState } from "react";
import { SiteDraft } from "./SiteReply";
import { adjacentEvents, newsProducts } from "./useNewsFilters";
import { useApp } from "./ui";

function Preview({ controls }) {
  const { db } = useApp();
  const { banks, product, q, topic, dates } = controls;
  const [requestId] = useState(() =>
    crypto.getRandomValues(new Uint32Array(4)).join("-"),
  );
  const short = Array.from(q).slice(0, 55).join("");
  const watch = {
    title: "Market Watch · «" + short + (short !== q ? "…" : "") + "»",
    goal: "Находи публикации и обновления по сохранённым фильтрам Market Watch.",
    banks,
    products: product === "any" ? [] : [product],
    sources: ["news"],
    newsFilter: { phrase: q, topic },
    condition: { kind: "news" },
    when: { kind: "event", interval: 60 },
    steps: 1,
  };
  const themes = {
    main: "Сигналы рынка",
    ...db.topics,
    ...adjacentEvents,
    all: "Вся лента",
  };
  return (
    <details className="newsMonitor">
      <summary>Следить за этим поиском</summary>
      <SiteDraft result={{ watch, requestId }}>
        <span>
          {themes[topic]} · {newsProducts[product]} ·{" "}
          {banks.map((b) => db.banks[b]?.[0] || b).join(", ") || "Все банки"}
        </span>
        {short !== q && <span>Фраза целиком · {q}</span>}
        <small>
          Первый запуск запомнит найденное. Затем агент будет проверять ленту
          каждый час и сообщать о новых публикациях и правках в приложении.
        </small>
        {(dates.dateFrom || dates.dateTo) && (
          <small>Поиск продолжится без ограничения по дате.</small>
        )}
      </SiteDraft>
    </details>
  );
}

export function NewsDraft({ controls }) {
  const { db } = useApp();
  if (
    !db.account ||
    !controls.q ||
    !controls.q.normalize("NFKC").replace(/[«»“”„"‐‑‒–—−\s-]/gu, "")
  )
    return null;
  return (
    <Preview
      key={JSON.stringify([
        controls.q,
        controls.topic,
        controls.product,
        controls.banks,
      ])}
      controls={controls}
    />
  );
}
