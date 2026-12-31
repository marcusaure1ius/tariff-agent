import { useMemo, useState } from "react";

export const emptyRange = { dateFrom: null, dateTo: null };
export const adjacentEvents = {
  innovation: "Технологии и сервисы",
  partnership: "Партнёрства",
  promo: "Акции",
};
export const newsProducts = {
  any: "Все направления",
  rko: "РКО",
  savings: "Накопительные счета",
  deposit: "Срочные депозиты",
  overnight: "Овернайт",
  tax: "Налоговая копилка",
};
const defaults = {
  q: "",
  topic: "main",
  product: "any",
  banks: [],
  days: 0,
  range: emptyRange,
};
const moscowDay = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Europe/Moscow",
});
// Calendar fields represent wall dates in the browser, regardless of its timezone.
const localDay = new Intl.DateTimeFormat("sv-SE");

function lastDays(today, days) {
  const dateTo = new Date(today + "T00:00:00");
  const dateFrom = new Date(dateTo);
  dateFrom.setDate(dateFrom.getDate() - days + 1);
  return { dateFrom, dateTo };
}

export function useNewsFilters(news, today) {
  const [filters, set] = useState(defaults);
  const { topic, product, banks, days, range } = filters;
  const dates = useMemo(
    () => (days ? lastDays(today, days) : range),
    [days, today, range],
  );
  const items = useMemo(() => {
    const start = dates.dateFrom && localDay.format(dates.dateFrom);
    const end = dates.dateTo && localDay.format(dates.dateTo);
    return news.filter((n) => {
      if (Object.hasOwn(adjacentEvents, topic)) {
        if (n.event !== topic) return false;
      } else if (
        topic === "main"
          ? !["tariff", "product", "market"].includes(n.topic)
          : topic !== "all" && topic !== n.topic
      )
        return false;
      if (product !== "any" && !n.directions?.includes(product)) return false;
      if (banks.length && !banks.includes(n.bank)) return false;
      if (!start) return true;
      if (n.undated || !n.date) return false;
      const stamp = Date.parse(n.date);
      if (!Number.isFinite(stamp)) return false;
      const day = moscowDay.format(stamp);
      return day >= start && day <= end;
    });
  }, [news, topic, product, banks, dates]);
  const update = (patch) => set((old) => ({ ...old, ...patch }));
  const reset = () => set(defaults);
  const showAll = () => set((old) => ({ ...defaults, topic: "all", q: old.q }));
  return { items, showAll, controls: { ...filters, dates, update, reset } };
}
