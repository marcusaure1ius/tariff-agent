import Dictation from "./Dictation";
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import Inbox, { useInbox } from "./Inbox";
import TestBuild from "./TestBuild";
import { PagePanel } from "./OfficialPages";
import { SiteDraft, SiteCitation } from "./SiteReply";
import { SectionData } from "./SectionData";
import { GapPanel, ChannelPanel, RuntimePanel } from "./Monitoring";
import { Input } from "@alfalab/core-components-input";
import {
  ChartNoAxesCombined,
  RefreshCw,
  FileSearch,
  ListChecks,
  Bell,
  MessageSquare,
  ArrowUp,
  Menu,
  X,
  LogOut,
  UserRound,
} from "lucide-react";
import "@alfalab/core-components-vars/colors-bluetint.css";
import "@alfalab/core-components-vars/colors-addons.css";
import "@alfalab/core-components-vars/shadows-bluetint.css";
import "@alfalab/core-components-vars/border-radius.css";
import "@alfalab/core-components-vars/gaps.css";
import "@alfalab/core-components-vars/common.css";
import "@alfalab/core-components-vars/typography-vars.css";
import {
  api,
  bindAccount,
  Context,
  useApp,
  Btn,
  Logo,
  Alfa,
  Panel,
  External,
  money,
} from "./ui";
import { Changes, News, Rate } from "./Overview";
import { Documents, UploadPanel, DocumentPanel, Mapping } from "./Documents";
import { Dashboard, Matrix, Manage, Archive, SourceForm } from "./Workspace";
import "./styles.css";
import "./workspace.css";
import { Knowledge } from "./Insights";
import "./radar.css";
import "./products.css";
import "./portraits.css";
import "./indices.css";

import { Schedule } from "./RunSchedule";

import { deferred } from "./deferred";

const sections = {
  research: () => import("./Research"),
  indices: () => import("./Indices"),
  tasks: () => import("./Tasks"),
  savings: () => import("./Savings"),
  profiles: () => import("./Portraits"),
  products: () => import("./Products"),
  review: () => import("./Review"),
};
const Research = deferred(sections.research);
const Indices = deferred(sections.indices);
const Tasks = deferred(sections.tasks);
const Savings = deferred(sections.savings, "Savings");
const Profiles = deferred(sections.profiles, "Profiles");
const Review = deferred(sections.review, "Review");
const Products = deferred(sections.products, "Products");
const CoveragePanel = deferred(sections.savings, "CoveragePanel", true);
const ProductPanel = deferred(sections.products, "ProductPanel", true);
const ExtractionPanel = deferred(sections.review, "ExtractionPanel", true);
const AccountPanel = deferred(
  () => import("./AccountPanel"),
  "AccountPanel",
  true,
);

function Ask({ question = "" }) {
  const { db, bankName, go, close, show, submit, busy } = useApp();
  const [voice, talk] = useState(false);
  const [observedPage, viewPage] = useState(null);
  const [q, set] = useState(question),
    [result, answer] = useState(),
    [loading, wait] = useState(false);
  async function background() {
    if (loading || voice || q.trim().length < 2) return;
    wait(true);
    try {
      const row = await api("research", {
        question: q.trim(),
        requestId: crypto.randomUUID(),
      });
      close();
      go("research?study=" + row.id);
    } catch (e) {
      answer({ text: e.message });
    } finally {
      wait(false);
    }
  }
  async function send(text) {
    if (!text.trim() || loading || voice) return;
    set(text);
    wait(true);
    try {
      const data = await api("ask", { text });
      answer({
        ...data,
        request: text.trim(),
        requestId: data.watch
          ? crypto.getRandomValues(new Uint32Array(4)).join("-")
          : undefined,
      });
    } catch (e) {
      answer({ text: e.message });
    } finally {
      wait(false);
    }
  }
  if (observedPage)
    return <PagePanel id={observedPage} onDismiss={() => viewPage(null)} />;
  return (
    <Panel title="Спросить агента">
      <small>
        {result?.siteHistory && result.request === q.trim()
          ? "Ответ по архиву сайтов на сервере Радара. Модель не вызывалась."
          : db.model
            ? "Для части вопросов используется внешняя модель. Используйте только открытые данные."
            : "Поиск по документам и новостям на этом устройстве"}
      </small>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(q);
        }}
      >
        <Input
          block
          value={q}
          maxLength={800}
          onChange={(e) => set(e.target.value)}
          placeholder="Спросите о тарифах или новостях"
          rightAddons={
            <button
              className="send"
              disabled={voice || loading || busy}
              type="submit"
              aria-label="Спросить"
            >
              <ArrowUp size={19} />
            </button>
          }
        />
      </form>
      {db.account && (
        <Dictation
          max={800}
          value={q}
          change={set}
          disabled={busy || loading}
          onBusy={talk}
        />
      )}
      {db.account && (
        <Btn
          icon={FileSearch}
          view="outlined"
          disabled={voice || loading || busy || q.trim().length < 2}
          onClick={background}
        >
          Исследовать в фоне локально
        </Btn>
      )}
      {!loading &&
        !result &&
        [
          "Сравни «Ноль за обслуживание» Альфы и «Простой» Т-Банка для ЮЛ в Москве за месяц с 500 000 ₽ поступлений и 10 внешними платежами.",
          "Сколько стоит платёж в Т-Банке?",
          "Какие тарифы изменились?",
          "Что изменилось на сайте Сбера по депозитам?",
          "Какие продукты запустили?",
          "Добавь банк Хлынов https://www.bank-hlynov.ru/business/rko-dlya-biznesa/",
        ].map((t) => (
          <button key={t} className="prompt" onClick={() => send(t)}>
            {t}
          </button>
        ))}
      {loading ? (
        <small>Ищу данные…</small>
      ) : (
        result && (
          <div>
            <div className="answer">
              {result.text
                .split(/(\*\*[^*]+\*\*)/g)
                .map((v, i) =>
                  v.startsWith("**") ? (
                    <strong key={i}>{v.slice(2, -2)}</strong>
                  ) : (
                    v
                  ),
                )}
            </div>
            {result.proposal && (
              <div className="sourceProposal">
                <small>
                  {
                    {
                      page: "Страница тарифов",
                      press: "Пресс-центр",
                      catalog: "Каталог",
                      file: "Сборник",
                    }[result.proposal.kind]
                  }
                </small>
                <External href={result.proposal.url}>
                  {result.proposal.url}
                </External>
                <div className="flex">
                  {!db.account || db.account.admin ? (
                    <Btn
                      view="primary"
                      disabled={busy || q.trim() !== result.request}
                      onClick={async () => {
                        if (await submit("sources", result.proposal))
                          answer({
                            text: "Источник есть в реестре. При следующем обходе агент его проверит.",
                          });
                      }}
                    >
                      Подтвердить источник
                    </Btn>
                  ) : (
                    <p>Добавить источник может администратор.</p>
                  )}
                  <Btn disabled={busy} onClick={() => answer(null)}>
                    Отменить
                  </Btn>
                </div>
              </div>
            )}
            {result.warning && <small>{result.warning}</small>}
            {result.model && (
              <small>
                {result.model}
                {result.tokens ? " · учтено токенов " + result.tokens : ""}
              </small>
            )}
            {result.refs?.map((r) => (
              <p className="citation" key={r.n}>
                <External href={r.url}>
                  [{r.n}] {r.bank && db.banks[r.bank] ? bankName(r.bank) : ""}{" "}
                  {r.title}
                  {r.loc && " · " + r.loc} {r.date}
                </External>
                {result.siteHistory && (
                  <SiteCitation record={r} onOpen={viewPage} />
                )}
              </p>
            ))}
            {db.account && result.siteHistory && result.watch && (
              <SiteDraft
                key={result.requestId}
                result={result}
                disabled={
                  voice || busy || loading || result.request !== q.trim()
                }
              />
            )}
            {result.rows?.map((r, i) => (
              <button
                className="line flex"
                key={i}
                onClick={() => show({ type: "rate", row: r })}
              >
                <Logo bank={r.bank} />
                <span className="grow">
                  {bankName(r.bank)} · {r.plan}
                  <small>{db.services[r.service][0]}</small>
                </span>
                <b>
                  {r.before !== undefined && money(r.before, r.service) + " → "}
                  {money(r.amount, r.service)}
                </b>
              </button>
            ))}
            {result.news?.map((n, i) => (
              <p key={i}>
                {n.url ? <External href={n.url}>{n.title}</External> : n.title}
              </p>
            ))}
          </div>
        )
      )}
    </Panel>
  );
}

const pages = {
  overview: ["Обзор", Dashboard],
  inbox: ["Уведомления", Inbox],
  profiles: ["Портреты", Profiles],
  indices: ["Индексы", Indices],
  knowledge: ["База знаний", Knowledge],
  matrix: ["Матрица", Matrix],
  savings: ["Накопления", Savings],
  research: ["Исследования", Research],
  tasks: ["Задания", Tasks],
  history: ["Изменения", Changes],
  products: ["Продукты", Products],
  news: ["Новости", News],
  review: ["Проверка", Review],
  docs: ["Сборники", Documents],
  sources: ["Источники", Manage],
};
function SectionIcon({ name }) {
  if (name === "indices")
    return (
      <ChartNoAxesCombined
        className="sectionIcon"
        size={22}
        aria-hidden="true"
      />
    );
  if (name === "inbox")
    return <Bell className="sectionIcon" size={22} aria-hidden="true" />;
  if (name === "tasks")
    return <ListChecks className="sectionIcon" size={22} aria-hidden="true" />;
  if (name === "research")
    return <FileSearch className="sectionIcon" size={22} aria-hidden="true" />;
  return (
    <img
      alt=""
      className="sectionIcon"
      width={22}
      height={22}
      src={"/icons/" + name + ".svg"}
    />
  );
}
function Navigation({ page }) {
  const { db, go, show, submit, inbox } = useApp();
  const [open, toggle] = useState(false);
  const trigger = React.useRef(null);
  const header = React.useRef(null);
  useEffect(() => {
    if (!open) return;
    const escape = (event) => {
      if (event.key === "Escape") {
        toggle(false);
        trigger.current?.focus();
      }
    };
    const outside = (e) => {
      if (!header.current?.contains(e.target)) toggle(false);
    };
    window.addEventListener("keydown", escape);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      window.removeEventListener("keydown", escape);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [open]);
  return (
    <header className="sidebar" ref={header}>
      <div className="brandRow">
        <button
          className="brand"
          onClick={() => {
            toggle(false);
            go("overview");
          }}
        >
          <Alfa width={32} height={32} />
          Тарифный радар
        </button>
        <button
          ref={trigger}
          className="navTrigger"
          aria-controls="sections"
          aria-expanded={open}
          aria-label="Разделы"
          onClick={() => toggle(!open)}
        >
          {open ? <X size={22} /> : <Menu size={22} />}
        </button>
      </div>
      <nav
        id="sections"
        className={open ? "expanded" : ""}
        aria-label="Разделы радара"
      >
        {Object.entries(pages)
          .filter(
            ([k]) => !["research", "tasks", "inbox"].includes(k) || db.account,
          )
          .map(([k, [name]]) => {
            return (
              <a
                key={k}
                href={"#" + k}
                aria-current={page === k ? "page" : undefined}
                onClick={(e) => {
                  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
                  e.preventDefault();
                  toggle(false);
                  go(k);
                  document
                    .getElementById("content")
                    .focus({ preventScroll: true });
                }}
              >
                <SectionIcon name={k} />
                {name}
                {k === "inbox" && !!inbox?.view?.unread && (
                  <span
                    className="inboxBadge"
                    aria-label={"Непрочитанные · " + inbox.view.unread}
                  >
                    {inbox.view.unread > 99 ? "99+" : inbox.view.unread}
                  </span>
                )}
              </a>
            );
          })}
        {db.account && (
          <button
            className="logout accountNav"
            onClick={() => {
              toggle(false);
              show({ type: "account" });
            }}
          >
            <UserRound size={20} />
            Профиль и доступ
          </button>
        )}
        {db.canLogout && (
          <button
            className="logout"
            onClick={async () => {
              if (await submit("logout", {})) {
                if ("BroadcastChannel" in window) {
                  const events = new BroadcastChannel("radar.session");
                  events.postMessage("changed");
                  events.close();
                }
                window.location.replace("/");
              }
            }}
          >
            <LogOut size={20} /> Выйти
          </button>
        )}
      </nav>
      <button
        className="schedule"
        aria-label="Расписание проверки"
        onClick={() => {
          toggle(false);
          show({ type: "schedule" });
        }}
      >
        <SectionIcon name="schedule" />
        <span>
          Расписание
          <small>
            {db.monitoring?.next
              ? db.monitoring.next.slice(11, 16) + " МСК"
              : "Отключено"}
          </small>
        </span>
      </button>
    </header>
  );
}
const panels = {
  account: AccountPanel,
  gap: GapPanel,
  coverage: CoveragePanel,
  channel: ChannelPanel,
  runtime: RuntimePanel,
  schedule: Schedule,
  source: SourceForm,
  archive: Archive,
  ask: Ask,
  product: ProductPanel,
  doc: DocumentPanel,
  official: PagePanel,
  upload: UploadPanel,
  rate: Rate,
  map: Mapping,
  extraction: ExtractionPanel,
};
function App() {
  const [activity, setActivity] = useState(null);
  const refreshId = React.useRef(0);
  const [db, update] = useState(null),
    [notice, notify] = useState(""),
    [route, setRoute] = useState(location.hash),
    [panel, show] = useState(null),
    [busy, toggle] = useState(false);
  const inbox = useInbox(db, route);
  const close = () => show(null);
  function go(key, bank) {
    location.hash = key + (bank ? "?bank=" + encodeURIComponent(bank) : "");
    window.scrollTo(0, 0);
  }
  async function refresh() {
    const request = ++refreshId.current;
    try {
      const data = await api("state?view=desk");
      if (request === refreshId.current) {
        bindAccount(data);
        update(data);
      }
    } catch {
      if (request === refreshId.current) notify("Нет связи с сервером");
    }
  }
  useEffect(() => {
    refresh();
    const channel =
      "BroadcastChannel" in window
        ? new BroadcastChannel("radar.session")
        : null;
    if (channel) channel.onmessage = () => window.location.reload();
    const warn = (e) => notify(e.detail);
    window.addEventListener("radar:preference-error", warn);
    const onHash = () => {
      if (location.hash.startsWith("#join=")) {
        window.location.replace("/login/" + location.hash);
        return;
      }
      window.scrollTo(0, 0);
      setRoute(location.hash);
      close();
    };
    window.addEventListener("hashchange", onHash);
    return () => {
      channel?.close();
      window.removeEventListener("radar:preference-error", warn);
      window.removeEventListener("hashchange", onHash);
    };
  }, []);
  useEffect(() => {
    let disposed = false,
      timer,
      checkpoint,
      fullAt = Date.now();
    async function poll() {
      let wait = 10000;
      try {
        const state = await api("overview/activity");
        if (disposed) return;
        setActivity(state);
        const key = JSON.stringify(state.checkpoint);
        if (
          (checkpoint !== undefined && checkpoint !== key) ||
          Date.now() - fullAt > 29000
        ) {
          await refresh();
          fullAt = Date.now();
        }
        checkpoint = key;
        wait = state.running ? 4000 : 10000;
      } catch {
        if (!disposed) setActivity({ error: true });
      } finally {
        if (!disposed) timer = setTimeout(poll, wait);
      }
    }
    poll();
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [db?.job?.id, db?.running]);
  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => notify(""), 4500);
    return () => clearTimeout(t);
  }, [notice]);
  async function submit(path, body) {
    toggle(true);
    try {
      const r = await api(path, body);
      if (path === "logout") return true;
      await refresh();
      notify(r.message || "Сохранено");
      return true;
    } catch (e) {
      notify(e.message);
      return false;
    } finally {
      toggle(false);
    }
  }
  function run(key) {
    submit("run/" + key, {}).then((ok) => {
      if (ok) {
        notify("Проверка запущена");
        if (key === "all" || key === "news") go("sources");
      }
    });
  }
  if (!db) return <div className="empty">{notice || "Загружаю данные…"}</div>;
  const [key, query] = route.slice(1).split("?");
  const page =
    Object.hasOwn(pages, key) &&
    (!["research", "tasks", "inbox"].includes(key) || db.account)
      ? key
      : "overview";
  const bank = new URLSearchParams(query).get("bank");
  const [name, Page] = pages[page],
    Dialog = panels[panel?.type];
  const ctx = {
    db,
    inbox,
    activity,
    data: db,
    initialBank:
      Object.hasOwn(db.banks, bank) ||
      (page === "sources" && Object.hasOwn(db.feeds, bank))
        ? bank
        : "",
    go,
    show,
    close,
    submit,
    busy,
    run,
    notice,
    bankName: (key) => db.banks[key]?.[0] || key,
  };
  return (
    <Context.Provider value={ctx}>
      <a
        className="skip"
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content").focus();
        }}
      >
        К содержанию
      </a>
      <Navigation page={page} />
      <main className="wrap" id="content" tabIndex={-1}>
        <TestBuild />
        <div className="spread topline">
          <div className="flex title">
            <h1>{page === "overview" ? "Обзор рынка" : name}</h1>
          </div>
          <div className="flex">
            {(!db.account || db.account.admin) && (
              <Btn
                icon={RefreshCw}
                loading={db.running}
                disabled={db.running}
                view="outlined"
                onClick={() => run(page === "news" ? "news" : "all")}
              >
                {db.running ? "Проверяю" : "Обновить"}
              </Btn>
            )}
            <Btn
              icon={MessageSquare}
              view="primary"
              onClick={() => show({ type: "ask" })}
            >
              Спросить агента
            </Btn>
          </div>
        </div>
        <SectionData
          view={
            { sources: "sources", knowledge: "records", products: "products" }[
              page
            ]
          }
        >
          <React.Suspense
            key={route}
            fallback={
              <div className="empty" role="status">
                Загружаю раздел…
              </div>
            }
          >
            <Page />
          </React.Suspense>
        </SectionData>
      </main>
      {Dialog && (
        <React.Suspense
          key={panel.type + panel.id}
          fallback={
            <div className="notice" role="status">
              Открываю…
            </div>
          }
        >
          <Dialog {...panel} />
        </React.Suspense>
      )}
      {notice && !panel && (
        <div className="notice" role="status">
          {notice}
        </div>
      )}
    </Context.Provider>
  );
}
if (location.hash.startsWith("#join="))
  window.location.replace("/login/" + location.hash);
else createRoot(document.getElementById("root")).render(<App />);
