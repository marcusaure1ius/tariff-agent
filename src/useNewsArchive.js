import { useEffect, useRef, useState } from "react";
import { api } from "./ui";

// Dates from the picker are wall dates on the user's device. The server
// compares the publication's Moscow day, just like the local filter.
const calendarDay = new Intl.DateTimeFormat("sv-SE");
function archiveQuery(controls, story) {
  const { topic, product, banks, dates } = controls;
  const q = new URLSearchParams({ size: "40" });
  if (story) {
    q.set("story", story);
    return q.toString();
  }
  q.set("topic", topic);
  if (controls.q) q.set("q", controls.q);
  if (product !== "any") q.set("product", product);
  if (banks.length) q.set("bank", banks.join(","));
  if (dates.dateFrom) q.set("start", calendarDay.format(dates.dateFrom));
  if (dates.dateTo) q.set("end", calendarDay.format(dates.dateTo));
  return q.toString();
}
const start = { items: [], total: 0, loading: true };

export function useNewsArchive(enabled, controls, story, revision) {
  const query = enabled ? archiveQuery(controls, story) : "";
  const [page, setPage] = useState(start);
  const request = useRef();
  function read(key, cursor) {
    request.current?.abort();
    const active = new AbortController();
    request.current = active;
    setPage((before) =>
      cursor
        ? { ...before, loading: true, error: "" }
        : { ...start, key, revision },
    );
    const suffix = cursor ? "&after=" + encodeURIComponent(cursor) : "";
    api("news?" + key + suffix, null, active.signal)
      .then((data) => {
        if (active.signal.aborted) return;
        if (new URLSearchParams(key).has("q") && !data.search)
          throw Error("Эта версия сервера ещё не поддерживает поиск в архиве.");
        setPage((before) => {
          if (data.reset)
            return { ...before, loading: false, refresh: true, more: null };
          if (!cursor) return { ...data, key, revision, loading: false };
          const used = new Set(before.items.map((n) => n.id || n.url));
          const items = [
            ...before.items,
            ...data.items.filter((n) => !used.has(n.id || n.url)),
          ];
          return {
            ...data,
            key,
            revision: before.revision,
            highlights: before.highlights,
            loading: false,
            items,
            refresh: before.total !== data.total,
          };
        });
      })
      .catch((error) => {
        if (!active.signal.aborted)
          setPage((before) => ({
            ...before,
            loading: false,
            error: error.message || "Не удалось открыть ленту.",
          }));
      });
  }
  useEffect(() => {
    if (query) read(query);
    else setPage(start);
    return () => request.current?.abort();
  }, [query]);
  if (!query) return null;
  const current = page.key === query ? page : start;
  return {
    ...current,
    refresh: current.refresh || (current.key && current.revision !== revision),
    reload: () => read(query),
    more: current.more ? () => read(query, current.more) : null,
  };
}
