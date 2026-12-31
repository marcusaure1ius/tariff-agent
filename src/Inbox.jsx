import React, { useState, useEffect, useRef } from "react";
import {
  Bell,
  CalendarDays,
  CheckCheck,
  Check,
  ArrowRight,
  Files,
  Globe,
  History,
  ListChecks,
  Newspaper,
  Mail,
  Search,
} from "lucide-react";
import { api, useApp, Btn, External, dayLabel, date, Logo } from "./ui";
import { fileTarget } from "./Evidence";
import { bandSummary } from "./FeeBands";
import { ChangeEvidence } from "./ChangeNotes";
import "./inbox.css";
import { normalizeSearch } from "./noticeSearch";
import { AccountEdition, matchNotice } from "./AccountEdition";

export function useInbox(db, route) {
  const [view, set] = useState(null),
    [error, fail] = useState(""),
    [busy, block] = useState(false);
  const serial = useRef(0);
  const personal = !!db?.account;
  const visible = route.split("?")[0] === "#inbox";
  async function refresh() {
    if (!personal) return;
    const request = ++serial.current;
    try {
      const data = await api("inbox");
      if (request === serial.current) {
        set(data);
        fail("");
      }
    } catch (e) {
      if (request === serial.current) {
        set(null);
        fail(e.message);
      }
    }
  }
  useEffect(() => {
    if (!busy && personal) refresh();
    if (!personal) set(null);
    return () => {
      serial.current++;
    };
  }, [db, visible, busy, personal]);
  async function mark(rows, read = true) {
    if (!rows.length || busy) return false;
    block(true);
    fail("");
    try {
      await api("inbox", { events: rows.map((x) => x.id), read });
      set((old) => {
        if (!old) return null;
        const changed = new Set(rows.map((x) => x.id));
        const items = old.items.map((x) =>
          changed.has(x.id)
            ? { ...x, readAt: read ? Math.floor(Date.now() / 1000) : null }
            : x,
        );
        return { ...old, items, unread: items.filter((x) => !x.readAt).length };
      });
      return true;
    } catch (e) {
      set(null);
      fail(e.message);
      return false;
    } finally {
      block(false);
    }
  }
  return { view, error, busy, refresh, mark };
}
const types = {
  task: "Задания",
  rate: "Тарифы",
  document: "Документы",
  site: "Сайты банков",
  market: "Market Watch",
  daily: "Сводки",
};
const icons = {
  task: ListChecks,
  rate: History,
  document: Files,
  site: Globe,
  market: Newspaper,
  daily: CalendarDays,
};
const taskLink = (x) =>
  "tasks?" +
  new URLSearchParams({
    task: x.task,
    run: x.run,
    ...(x.team ? { team: x.team } : {}),
  });
const docId = (x) => /^[a-f0-9]{32}$/.test(x || "");
const change = (db, id) =>
  db.history.find(
    (x) => x.eventKey === id || x.areas?.some((a) => a.eventKey === id),
  );
function Time({ stamp }) {
  return (
    <time dateTime={stamp ? new Date(stamp * 1000).toISOString() : undefined}>
      {stamp ? date(stamp * 1000, true) + " МСК" : "Без даты"}
    </time>
  );
}
function Notice({ entry: r }) {
  const { db, show, go, inbox } = useApp();
  const Icon = icons[r.kind];
  const row = r.event ? change(db, r.event) : null;
  const daily = r.kind === "daily",
    market = r.kind === "market",
    task = r.kind === "task";
  const document = r.kind === "document" && docId(r.doc) && !r.edition;
  const action = document
    ? "Что изменилось"
    : r.kind === "site" && docId(r.page)
      ? "Сравнить редакции"
      : task
        ? "Открыть результат"
        : row
          ? "Сравнить условия"
          : market
            ? "В Market Watch"
            : daily
              ? "Весь обзор"
              : "";
  const bankName = db.banks[r.bank]?.[0];
  async function open() {
    if (!r.readAt && !(await inbox.mark([r]))) return;
    if (document) show({ type: "doc", id: r.doc });
    else if (r.kind === "site") show({ type: "official", id: r.page });
    else if (task) go(taskLink(r));
    else if (row) show({ type: "rate", row });
    else if (market)
      go("news" + (r.article ? "?story=" + encodeURIComponent(r.article) : ""));
    else if (daily) go("overview");
  }
  return (
    <article
      className={
        "inboxItem" +
        (r.readAt ? "" : " isNew") +
        (r.attention ? " attention" : "")
      }
    >
      <div className="inboxIcon">
        {bankName ? <Logo bank={r.bank} /> : <Icon size={20} />}
      </div>
      <div className="inboxContent">
        <div className="inboxMeta">
          {!r.readAt && (
            <span className="newDot" role="img" aria-label="Не прочитано" />
          )}
          <b>
            {bankName || r.owner || (task ? "Личное задание" : types[r.kind])}
          </b>
          {bankName && <span>{types[r.kind]}</span>}
          {r.attention && <strong>Резкое изменение</strong>}
          {(r.partial || r.status === "partial") && (
            <strong>С пробелами</strong>
          )}
          {["blocked", "failed"].includes(r.status) && (
            <strong>Проверьте задание</strong>
          )}
          <Time stamp={r.at} />
        </div>
        <h3>
          {r.title}
          {daily && " за " + dayLabel(r.day)}
        </h3>
        <p>
          {r.body}
          {r.start && " · с " + dayLabel(r.start)}
          {r.scope && " · " + r.scope}
        </p>
        {r.kind === "site" && (
          <small>
            Радар заметил изменение на сайте. Сверьте действующие условия со
            сборником.
          </small>
        )}
        {r.edition && <AccountEdition edition={r.edition} />}
        {r.kind === "document" && !r.edition && (
          <small>О новой цене сообщим после проверки условий.</small>
        )}
        {r.examples?.map((x) => (
          <p key={x.id}>
            Портрет {x.id} · при объёме{" "}
            {Number(x.volume).toLocaleString("ru-RU")} ₽ расходы меняются с{" "}
            {x.before} до {x.after} ₽.
          </p>
        ))}
        {row?.analysis && <ChangeEvidence note={row.analysis} />}
        {r.impact && <small>{r.impact}</small>}
        {daily && (!!r.news.length || !!r.changes.length) && (
          <details>
            <summary>Материалы сводки</summary>
            <div className="inboxDaily">
              {r.changes
                .map((id) => change(db, id))
                .filter(Boolean)
                .map((x) => (
                  <button
                    key={x.eventKey}
                    className="link"
                    onClick={() => show({ type: "rate", row: x })}
                  >
                    {db.banks[x.bank]?.[0]} · {x.plan} ·{" "}
                    {bandSummary(x) ||
                      (x.before != null && x.amount != null
                        ? x.before + " → " + x.amount + " " + x.unit
                        : x.kind)}
                  </button>
                ))}
              {r.news.map((x, i) => (
                <External key={i} href={x.url}>
                  {x.title}
                </External>
              ))}
            </div>
          </details>
        )}
        <div className="inboxActions">
          {action && (
            <button className="link" disabled={inbox.busy} onClick={open}>
              {action} <ArrowRight size={15} />
            </button>
          )}
          {r.url && (
            <External href={r.url}>
              {market ? "Публикация" : "Источник"}
            </External>
          )}
          {!row?.analysis && docId(r.doc) && (
            <External href={fileTarget(r.doc, r.location)}>
              {r.location || "Открыть документ"}
            </External>
          )}
          <button
            className="inboxMark"
            disabled={inbox.busy}
            onClick={() => inbox.mark([r], !r.readAt)}
          >
            {r.readAt ? <Mail size={15} /> : <Check size={15} />}
            {r.readAt ? "Вернуть в непрочитанные" : "Отметить прочитанным"}
          </button>
        </div>
      </div>
    </article>
  );
}

export default function Inbox() {
  const { db, inbox } = useApp();
  const { view, busy, error, mark, refresh } = inbox;
  const [type, choose] = useState("all"),
    [newOnly, filter] = useState(false),
    [search, ask] = useState("");
  const [count, limit] = useState(25);
  const words = normalizeSearch(search).split(/\s+/);
  const rows = (view?.items || [])
    .filter((r) => !newOnly || !r.readAt)
    .map((r) => matchNotice(r, db.banks[r.bank]?.[0], words))
    .filter(Boolean);
  const selected = rows.filter((r) => type === "all" || type === r.kind);
  const visible = selected.slice(0, count);
  const fresh = visible.filter((x) => !x.readAt);
  return (
    <section className="rsDesk inboxDesk">
      <div className="inboxControls">
        <div className="inboxTitle">
          <h2>
            {!view
              ? "События"
              : view.unread
                ? "Непрочитанные · " + view.unread
                : "Всё прочитано"}
          </h2>
          {!!fresh.length && (
            <Btn
              icon={CheckCheck}
              view="outlined"
              disabled={busy}
              onClick={() => mark(fresh)}
            >
              Отметить прочитанными · {fresh.length}
            </Btn>
          )}
        </div>
        <div className="inboxSearch">
          <label>
            <Search size={18} />
            <input
              type="search"
              aria-label="Поиск по уведомлениям"
              placeholder="Поиск по банку, названию или тексту"
              value={search}
              onChange={(e) => {
                ask(e.target.value);
                limit(25);
              }}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={newOnly}
              onChange={(e) => {
                filter(e.target.checked);
                limit(25);
              }}
            />{" "}
            Только непрочитанные
          </label>
        </div>
        <div className="inboxTypes">
          {Object.entries({ all: "Все", ...types }).map(([key, label]) => (
            <button
              key={key}
              aria-pressed={type === key}
              onClick={() => {
                choose(key);
                limit(25);
              }}
            >
              {label}{" "}
              <span>
                {key === "all"
                  ? rows.length
                  : rows.filter((x) => x.kind === key).length}
              </span>
            </button>
          ))}
        </div>
      </div>
      {error && (
        <p className="rsError" role="alert">
          {error}{" "}
          <button className="link" onClick={refresh}>
            Попробовать снова
          </button>
        </p>
      )}
      {visible.length ? (
        <div className="inboxList">
          {visible.map((x) => (
            <Notice entry={x} key={x.id} />
          ))}
        </div>
      ) : (
        !error && (
          <div className="rsBlank">
            <Bell size={30} />
            <h2>
              {!view
                ? "Загружаем события…"
                : newOnly
                  ? "Непрочитанных уведомлений нет"
                  : "Здесь пока нет событий"}
            </h2>
            <p>
              {view?.items.length
                ? "Измените запрос или снимите фильтры."
                : "Радар сохраняет здесь результаты заданий, изменения тарифов и сводки."}
            </p>
          </div>
        )
      )}
      {selected.length > count && (
        <Btn view="outlined" onClick={() => limit((n) => n + 25)}>
          Показать ещё · {selected.length - count}
        </Btn>
      )}
      {view && (
        <small>
          По {view.limit} последних событий каждого типа. Уведомления доступны
          только в Радаре. Отметки о прочтении видны только вам.
        </small>
      )}
    </section>
  );
}
