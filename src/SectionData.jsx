import React, { useEffect, useState } from "react";
import { Context, api, useApp, Btn } from "./ui";

// Keep the navigation and daily cards usable while the selected detail is loading.
export function SectionData({ view, children }) {
  const ctx = useApp();
  if (!view || !ctx.db.compact) return children;
  return (
    <Section key={view} view={view}>
      {children}
    </Section>
  );
}

function Section({ view, children }) {
  const ctx = useApp();
  const [content, setContent] = useState(null);
  const [error, fail] = useState("");
  const [retry, repeat] = useState(0);
  useEffect(() => {
    let fresh = true;
    api("state?view=" + view)
      .then((data) => {
        if (fresh) {
          setContent(data);
          fail("");
        }
      })
      .catch((e) => {
        if (fresh) fail(e.message);
      });
    return () => {
      fresh = false;
    };
  }, [view, ctx.db, retry]);
  if (error)
    return (
      <div className="empty" role="alert">
        {error}{" "}
        <Btn
          onClick={() => {
            fail("");
            repeat(retry + 1);
          }}
        >
          Повторить
        </Btn>
      </div>
    );
  if (!content)
    return (
      <div className="empty" role="status">
        Загружаю подробности…
      </div>
    );
  const db = { ...ctx.db, ...content };
  return (
    <Context.Provider value={{ ...ctx, db, data: db }}>
      {children}
    </Context.Provider>
  );
}
