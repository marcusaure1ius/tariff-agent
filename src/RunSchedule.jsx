import React, { useState } from "react";
import { Plus, X } from "lucide-react";
import { Btn, Panel, Select, date, useApp } from "./ui";
import ExtractionResult from "./ExtractionResult";
import "./run-schedule.css";

const rssChoices = {
  0: "Только во время полного обхода",
  30: "Каждые 30 минут",
  60: "Каждый час",
  120: "Каждые 2 часа",
};

const labels = {
  off: "Отключено",
  late: "Задержка запуска",
  upcoming: "По плану",
  running: "В работе",
  queued: "В очереди",
  done: "Завершено",
  partial: "Есть пробелы",
  failed: "Ошибка",
  cancelled: "Отменено",
};
function elapsed(n) {
  if (n == null) return "—";
  const h = Math.floor(n / 3600),
    m = Math.floor(n / 60) % 60;
  return h ? h + " ч " + m + " мин" : m ? m + " мин" : n + " с";
}

export function Schedule() {
  const { db, submit, close } = useApp(),
    schedule = db.schedule;
  const [days, setDays] = useState(schedule.days);
  const [times, setTimes] = useState(schedule.times || [schedule.time]);
  const [publish, setPublish] = useState(schedule.publish);
  const [rssMinutes, setRssMinutes] = useState(schedule.rssMinutes || 0);
  const problem =
    new Set(times).size !== times.length
      ? "Укажите разное время запусков."
      : publish < [...times].sort()[0]
        ? "Обзор должен выйти после первого запуска."
        : "";
  if (db.account && !db.account.admin)
    return (
      <Panel title="Расписание проверок">
        <p>Время московское. Расписание меняет администратор.</p>
        <p>
          {days.length
            ? days
                .map((d) => ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"][d])
                .join(", ") +
              " · " +
              times.join(", ")
            : "Запуски отключены"}
        </p>
        <p>Утренний обзор · {publish}</p>
        <p>Новостные ленты · {rssChoices[rssMinutes]}</p>
      </Panel>
    );
  return (
    <Panel title="Расписание проверок">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            !problem &&
            (await submit("schedule", { days, times, publish, rssMinutes }))
          )
            close();
        }}
      >
        <p>
          Полные проверки охватывают все банки и новостные ленты. Время
          московское.
        </p>
        <div className="week">
          {["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((day, i) => (
            <button
              type="button"
              key={day}
              aria-pressed={days.includes(i)}
              onClick={() =>
                setDays(
                  days.includes(i) ? days.filter((d) => d !== i) : [...days, i],
                )
              }
            >
              {day}
            </button>
          ))}
        </div>
        <div className="runTimes">
          {times.map((t, i) => (
            <label key={i}>
              Запуск {i + 1}
              <input
                type="time"
                required
                value={t}
                onChange={(e) =>
                  setTimes(times.map((v, j) => (i === j ? e.target.value : v)))
                }
              />
              {times.length > 1 && (
                <button
                  type="button"
                  aria-label={"Убрать запуск " + (i + 1)}
                  onClick={() => setTimes(times.filter((v, j) => i !== j))}
                >
                  <X size={16} />
                </button>
              )}
            </label>
          ))}
        </div>
        {times.length < 8 && (
          <Btn
            type="button"
            icon={Plus}
            onClick={() => setTimes([...times, ""])}
          >
            Добавить запуск
          </Btn>
        )}
        <div className="rssInterval">
          <span>Новостные ленты</span>
          <Select
            label="Интервал проверки лент"
            value={rssMinutes}
            onChange={(value) => setRssMinutes(Number(value))}
            options={rssChoices}
          />
          <small>
            {rssMinutes
              ? "В выбранные дни Радар читает RSS круглосуточно между обходами. Если он занят, проверка подождёт. Условия тарифов и платные модели в эти проверки не входят."
              : "Если лента быстро обновляется, добавьте проверки между полными обходами."}
          </small>
        </div>
        <label htmlFor="publishAt">Публикация обзора</label>
        <input
          id="publishAt"
          type="time"
          required
          value={publish}
          onChange={(e) => setPublish(e.target.value)}
        />
        {problem && <small role="alert">{problem}</small>}
        <small>
          {!days.length
            ? "Выберите дни, чтобы включить проверки."
            : db.monitoring?.paused
              ? "На сервере автозапуск выключен. Изменения сохранятся."
              : "При долгом сборе обзор выйдет вовремя с отметкой о пробелах. Следующая проверка встанет в очередь."}
        </small>
        <Btn view="primary" disabled={!!problem} type="submit">
          Сохранить
        </Btn>
      </form>
    </Panel>
  );
}

export function RunSchedule() {
  const { db, show } = useApp();
  const day = db.monitoring;
  if (!day) return null;
  return (
    <section className="runSchedule" aria-label="План на сегодня">
      <div className="spread">
        <b>Сегодня · МСК</b>
        <button className="link" onClick={() => show({ type: "schedule" })}>
          Настроить
        </button>
      </div>
      {day.schedulerMismatch && (
        <small>
          Настройки расписания на сервере различаются. Показан режим
          обработчика, который запускает проверки.
        </small>
      )}
      {!day.enabled && (
        <small>
          {day.paused
            ? "Автозапуск на сервере выключен. Доступна ручная проверка."
            : "Проверки по расписанию отключены."}
        </small>
      )}
      {day.rss && (
        <div className="rssPlan">
          <b>Новостные ленты · {rssChoices[day.rss.minutes].toLowerCase()}</b>
          {day.rss.busy && (
            <small>
              {day.rss.last?.status === "running"
                ? "Проверяем ленты"
                : "Следующая проверка дождётся свободного окна."}
            </small>
          )}
          {day.rss.next && (
            <small>Ближайшая проверка · {date(day.rss.next, true)} МСК</small>
          )}
          {day.rss.last && (
            <small>
              {labels[day.rss.last.status]} · {date(day.rss.last.at, true)} МСК
              · Лент {day.rss.last.checked} из {day.rss.last.total} · Новых
              записей {day.rss.last.new} · Исправлено {day.rss.last.changed}
              {day.rss.last.gaps > 0 &&
                " · Возможные пропуски в лентах · " + day.rss.last.gaps}
            </small>
          )}
        </div>
      )}
      <div className="daySlots">
        {day.slots.map((s) => (
          <div key={s.scheduled} className={"runSlot " + s.status}>
            <strong>{s.planned.slice(11, 16)}</strong>
            <span>{labels[s.status]}</span>
            {s.started && <small>Начало · {date(s.started, true)}</small>}
            {s.total > 0 && (
              <small>
                Банки и ленты · {s.done} из {s.total}
              </small>
            )}
            {s.delay >= 60 && <small>Задержка · {elapsed(s.delay)}</small>}
          </div>
        ))}
      </div>
      <small>
        {day.cutoff
          ? "Обзор опубликован · " + date(day.cutoff, true)
          : "Обзор по плану · " + db.schedule.publish}
        {day.queued > 0 ? " · В очереди " + day.queued : ""}
      </small>
      {!!day.runs.length && (
        <details className="method">
          <summary>Последние полные обходы · {day.runs.length}</summary>
          {day.runs.map((r) => (
            <article key={r.id}>
              <b>
                {r.planned
                  ? "План · " + date(r.planned, true)
                  : "Ручной запуск"}{" "}
                · {labels[r.status]}
              </b>
              <small>
                Начало · {r.started ? date(r.started, true) : "ожидается"}
                {r.finished ? " · Конец · " + date(r.finished, true) : ""}
              </small>
              <small>
                Задержка · {elapsed(r.delay)} · Длительность ·{" "}
                {elapsed(r.duration)}
              </small>
              <small>
                Банки и ленты · {r.done} из {r.total} · Файлы · {r.files} ·
                Отложено · {r.deferred}
              </small>
              {r.roster && (
                <small>
                  Адреса из реестра · запросили {r.roster.attempted} из{" "}
                  {r.roster.total} · прочитали {r.roster.read} · ошибок{" "}
                  {r.roster.errors}
                  {r.roster.deferred > 0 && " · отложили " + r.roster.deferred}
                  {r.roster.missing > 0 && " · без отчёта " + r.roster.missing}
                </small>
              )}
              <ExtractionResult summary={r.extractionSummary} />
              <small>
                Расходы на модели ·{" "}
                {r.cost?.toLocaleString("ru-RU", {
                  maximumFractionDigits: 6,
                }) ?? "—"}{" "}
                ₽
              </small>
              {Object.entries(r.recovered || {}).map(([key, at]) => (
                <small key={"retry-" + key}>
                  Повторный разбор · {db.banks[key]?.[0] || key} ·{" "}
                  {date(at, true)}
                </small>
              ))}
              {Object.entries(r.errors).map(([k, v]) => (
                <small key={k}>
                  {db.banks[k]?.[0] || k} · {v}
                </small>
              ))}
            </article>
          ))}
        </details>
      )}
    </section>
  );
}
