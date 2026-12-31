import { emptyRange, adjacentEvents } from "./useNewsFilters";
import React, { useMemo, useState } from "react";
import { Calendar } from "@alfalab/core-components-calendar";
import { useIsDesktop } from "@alfalab/core-components-mq";
import { UniversalDateInput } from "@alfalab/core-components-universal-date-input";
import { RotateCcw, Search, X } from "lucide-react";
import { Logo, Select, useApp } from "./ui";

const periods = [
  [1, "Сегодня"],
  [7, "7 дней"],
  [30, "30 дней"],
  [90, "90 дней"],
];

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

function SearchArchive({ q, update, reset, active }) {
  const [text, setText] = useState(q);
  const field = React.useRef(null);
  function clear() {
    setText("");
    update({ q: "" });
    field.current?.focus();
  }
  return (
    <>
      <button
        className="newsReset"
        onClick={() => {
          setText("");
          reset();
        }}
        disabled={!active && !q && !text}
      >
        <RotateCcw size={15} aria-hidden /> Сбросить
      </button>
      <form
        className="newsSearch"
        role="search"
        aria-label="Архив Market Watch"
        onSubmit={(e) => {
          e.preventDefault();
          const phrase = text.trim();
          setText(phrase);
          update({ q: phrase });
        }}
      >
        <div>
          <Search size={18} aria-hidden />
          <input
            ref={field}
            aria-label="Поиск в архиве Market Watch"
            type="text"
            inputMode="search"
            enterKeyHint="search"
            autoComplete="off"
            maxLength={160}
            spellCheck={false}
            placeholder="Заголовок, описание или источник"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape" && (q || text)) {
                e.preventDefault();
                clear();
              }
            }}
          />
          {!!(text || q) && (
            <button
              type="button"
              aria-label="Очистить поиск по архиву"
              onClick={clear}
            >
              <X size={16} aria-hidden />
            </button>
          )}
        </div>
        <button
          className="searchNewsSubmit"
          type="submit"
          disabled={!text.trim() && !q}
        >
          Найти
        </button>
      </form>
    </>
  );
}

export function NewsFilters({
  q = "",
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
      <SearchArchive q={q} update={update} reset={reset} active={active} />
    </div>
  );
}
