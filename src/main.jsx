import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import TestBuild from "./TestBuild";
import { Input } from "@alfalab/core-components-input";
import {
  RefreshCw,
  MessageSquare,
  ArrowUp,
  Menu,
  X,
  LogOut,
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
import { Review, ExtractionPanel } from "./Review";
import "./styles.css";
import "./workspace.css";
import { Knowledge } from "./Insights";
import { Profiles } from "./Portraits";
import { Products, ProductPanel } from "./Products";
import "./radar.css";
import "./products.css";
import "./portraits.css";

function Schedule() {
  const { db, submit, close } = useApp();
  const [days, set] = useState(db.schedule.days);
  return (
    <Panel title="Расписание проверок">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await submit("schedule", {
              days,
              time: e.target.time.value,
              publish: e.target.publish.value,
            })
          )
            close();
        }}
      >
        <p>
          Проверять тарифные сборники и RSS в выбранные дни по московскому
          времени.
        </p>
        <div className="week">
          {["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((day, i) => (
            <button
              type="button"
              key={day}
              aria-pressed={days.includes(i)}
              onClick={() =>
                set(
                  days.includes(i) ? days.filter((d) => d !== i) : [...days, i],
                )
              }
            >
              {day}
            </button>
          ))}
        </div>
        <label htmlFor="scanAt">Начало сбора</label>
        <input
          id="scanAt"
          type="time"
          required
          name="time"
          defaultValue={db.schedule.time}
        />
        <label htmlFor="publishAt">Публикация обзора</label>
        <input
          id="publishAt"
          name="publish"
          type="time"
          required
          defaultValue={db.schedule.publish}
        />
        <small>
          {days.length
            ? "Расписание работает, пока локальный сервер запущен. При позднем запуске проверка пройдёт в тот же день."
            : "Автопроверка отключена. Выберите дни для включения."}
        </small>
        <Btn view="primary" type="submit">
          Сохранить
        </Btn>
      </form>
    </Panel>
  );
}

function Ask({ question = "" }) {
  const { db, bankName, show, submit, busy } = useApp();
  const [q, set] = useState(question),
    [result, answer] = useState(),
    [loading, wait] = useState(false);
  async function send(text) {
    if (!text.trim() || loading) return;
    set(text);
    wait(true);
    try {
      answer({ ...(await api("ask", { text })), request: text.trim() });
    } catch (e) {
      answer({ text: e.message });
    } finally {
      wait(false);
    }
  }
  return (
    <Panel title="Спросить агента">
      <small>
        {db.model
          ? "Вопрос обрабатывается во внешней модели. Используйте только открытые данные."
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
              disabled={loading || busy}
              type="submit"
              aria-label="Спросить"
            >
              <ArrowUp size={19} />
            </button>
          }
        />
      </form>
      {!loading &&
        !result &&
        [
          "Сравни «Ноль за обслуживание» Альфы и «Простой» Т-Банка для ЮЛ в Москве за месяц с 500 000 ₽ поступлений и 10 внешними платежами.",
          "Сколько стоит платёж в Т-Банке?",
          "Какие тарифы изменились?",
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
                  <Btn disabled={busy} onClick={() => answer(null)}>
                    Отменить
                  </Btn>
                </div>
              </div>
            )}
            {result.warning && <small>{result.warning}</small>}
            {result.refs?.map((r) => (
              <p className="citation" key={r.n}>
                <External href={r.url}>
                  [{r.n}] {r.bank && db.banks[r.bank] ? bankName(r.bank) : ""}{" "}
                  {r.title}
                  {r.loc && " · " + r.loc} {r.date}
                </External>
              </p>
            ))}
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
  profiles: ["Портреты", Profiles],
  knowledge: ["База знаний", Knowledge],
  matrix: ["Матрица", Matrix],
  history: ["Изменения", Changes],
  products: ["Продукты", Products],
  news: ["Новости", News],
  review: ["Проверка", Review],
  docs: ["Сборники", Documents],
  sources: ["Источники", Manage],
};
function SectionIcon({ name }) {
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
  const { db, go, show, submit } = useApp();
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
        {Object.entries(pages).map(([k, [name]]) => {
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
            </a>
          );
        })}
        {db.canLogout && (
          <button
            className="logout"
            onClick={async () => {
              if (await submit("logout", {})) window.location.replace("/");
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
            {db.schedule.days.length ? db.schedule.time + " МСК" : "Отключено"}
          </small>
        </span>
      </button>
    </header>
  );
}
const panels = {
  schedule: Schedule,
  source: SourceForm,
  archive: Archive,
  ask: Ask,
  product: ProductPanel,
  doc: DocumentPanel,
  upload: UploadPanel,
  rate: Rate,
  map: Mapping,
  extraction: ExtractionPanel,
};
function App() {
  const [db, update] = useState(null),
    [notice, notify] = useState(""),
    [route, setRoute] = useState(location.hash),
    [panel, show] = useState(null),
    [busy, toggle] = useState(false);
  const close = () => show(null);
  function go(key, bank) {
    location.hash = key + (bank ? "?bank=" + encodeURIComponent(bank) : "");
    window.scrollTo(0, 0);
  }
  async function refresh() {
    try {
      update(await api("state"));
    } catch {
      notify("Нет связи с сервером");
    }
  }
  useEffect(() => {
    refresh();
    const onHash = () => {
      window.scrollTo(0, 0);
      setRoute(location.hash);
      close();
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    const timer = setInterval(refresh, db?.running ? 1800 : 30000);
    return () => clearInterval(timer);
  }, [db?.running]);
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
  const page = Object.hasOwn(pages, key) ? key : "overview";
  const bank = new URLSearchParams(query).get("bank");
  const [name, Page] = pages[page],
    Dialog = panels[panel?.type];
  const ctx = {
    db,
    data: db,
    initialBank: Object.hasOwn(db.banks, bank) ? bank : "",
    go,
    show,
    close,
    submit,
    busy,
    run,
    notice,
    bankName: (key) => db.banks[key][0],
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
            <Btn
              icon={RefreshCw}
              loading={db.running}
              disabled={db.running}
              view="outlined"
              onClick={() => run(page === "news" ? "news" : "all")}
            >
              {db.running ? "Проверяю" : "Обновить"}
            </Btn>
            <Btn
              icon={MessageSquare}
              view="primary"
              onClick={() => show({ type: "ask" })}
            >
              Спросить агента
            </Btn>
          </div>
        </div>
        <Page key={route} />
      </main>
      {Dialog && <Dialog {...panel} key={panel.type + panel.id} />}
      {notice && !panel && (
        <div className="notice" role="status">
          {notice}
        </div>
      )}
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")).render(<App />);
