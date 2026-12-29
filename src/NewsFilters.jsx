import React, { useMemo, useState } from "react";
import { Calendar } from "@alfalab/core-components-calendar";
import { useIsDesktop } from "@alfalab/core-components-mq";
import { UniversalDateInput } from "@alfalab/core-components-universal-date-input";
import { RotateCcw } from "lucide-react";
import { Logo, Select, useApp } from "./ui";

const periods = [
  [1, "Сегодня"],
  [7, "7 дней"],
  [30, "30 дней"],
  [90, "90 дней"],
];
const emptyRange = { dateFrom: null, dateTo: null };
export const adjacentEvents = {
  innovation: "Технологии и сервисы",
  partnership: "Партнёрства",
  promo: "Акции",
};
const defaults = {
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
  const showAll = () => set({ ...defaults, topic: "all" });
  return { items, showAll, controls: { ...filters, dates, update, reset } };
}

function bankSelection({ selectedMultiple }) {
  const count = selectedMultiple.length;
  if (count < 2) return selectedMultiple[0]?.content;
  return (
    <span className="bankOption">
      <span className="bankStack">
        {selectedMultiple.slice(0, 3).map(({ value }) => (
          <Logo key={value.id} bank={value.id} />
        ))}
      </span>
      {count} {count < 5 ? "банка" : "банков"}
    </span>
  );
}

export function NewsFilters({
  topic,
  product,
  banks,
  days,
  dates,
  update,
  reset,
}) {
  const { db } = useApp();
  const desktop = useIsDesktop(720);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [inputKey, setInputKey] = useState(0);
  const editing = React.useRef(false);
  const options = useMemo(
    () =>
      Object.fromEntries(
        Object.entries(db.banks).map(([id, [name]]) => [id, name]),
      ),
    [db.banks],
  );
  const maxDate = new Date(db.today + "T23:59:59").getTime();
  const clearDates = () => update({ days: 0, range: emptyRange });
  const active =
    topic !== "main" || product !== "any" || banks.length || dates.dateFrom;
  return (
    <div
      className="card newsFilters"
      role="group"
      aria-label="Фильтры новостей"
    >
      <div className="newsPeriod">
        <label htmlFor="news-date">Дата публикации</label>
        <UniversalDateInput
          key={inputKey}
          view="date-range"
          picker
          Calendar={Calendar}
          rangeBehavior="reset"
          disableUserInput={!desktop}
          autoCorrection={false}
          calendarOpen={calendarOpen}
          calendarProps={{ title: "Дата публикации" }}
          onCalendarOpenChange={(open) => {
            setCalendarOpen(open);
            // Discard a half-selected range when the picker is dismissed.
            if (!open && editing.current) {
              editing.current = false;
              setInputKey((key) => key + 1);
            }
          }}
          size={40}
          block
          clear
          breakpoint={720}
          placeholder="За всё время"
          id="news-date"
          value={dates}
          maxDate={maxDate}
          onInputChange={() => {
            editing.current = true;
          }}
          onChange={({ dateFrom, dateTo }) => {
            if (!dateFrom && !dateTo) {
              editing.current = false;
              clearDates();
            } else if (
              dateFrom &&
              dateTo &&
              dateFrom <= dateTo &&
              dateTo <= maxDate
            ) {
              editing.current = false;
              update({ days: 0, range: { dateFrom, dateTo } });
              if (desktop) setCalendarOpen(false);
            }
          }}
          onClear={() => {
            clearDates();
            // The input restores focus after clearing, which opens the picker.
            queueMicrotask(() => setCalendarOpen(false));
          }}
        />
      </div>
      <div className="newsBanks">
        <span>Банки</span>
        <Select
          label="Банки"
          placeholder="Все банки"
          multiple
          value={banks}
          options={options}
          valueRenderer={bankSelection}
          onChange={(banks) => update({ banks })}
        />
      </div>
      <div className="newsTopic">
        <span>Тематика</span>
        <Select
          label="Тематика"
          value={topic}
          onChange={(topic) => update({ topic })}
          options={{
            main: "Сигналы рынка",
            ...db.topics,
            ...adjacentEvents,
            all: "Вся лента",
          }}
        />
      </div>
      <div className="newsProduct">
        <span>Направление</span>
        <Select
          label="Направление новости"
          value={product}
          onChange={(product) => update({ product })}
          options={{
            any: "Все направления",
            rko: "РКО",
            savings: "Накопительные счета",
            deposit: "Срочные депозиты",
            overnight: "Овернайт",
            tax: "Налоговая копилка",
          }}
        />
      </div>
      <div className="newsQuick">
        {periods.map(([n, title]) => (
          <button
            key={n}
            aria-pressed={days === n}
            onClick={() =>
              update({ days: days === n ? 0 : n, range: emptyRange })
            }
          >
            {title}
          </button>
        ))}
      </div>
      <button className="newsReset" onClick={reset} disabled={!active}>
        <RotateCcw size={15} aria-hidden /> Сбросить
      </button>
    </div>
  );
}
