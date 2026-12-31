import { isRateChange, RateText } from "./RateMovement";
import { EditionLinks, isNewTransition, TransitionIntro } from "./ChangeNotes";
import { PortfolioReport } from "./CostDetail";
import Dictation from "./Dictation";
import { TaxPlan } from "./TaskCashflow";
import React, { useEffect, useState } from "react";
import {
  Archive,
  ArrowRight,
  CalendarClock,
  Check,
  ListFilter,
  ChevronDown,
  CirclePause,
  FilePlus2,
  ListChecks,
  Pencil,
  Play,
} from "lucide-react";
import { api, Btn, useApp, dayLabel } from "./ui";
import { editionLabel } from "./EditionFields";
import TaskEditor, {
  editionTemplate,
  initial,
  products,
  modes,
  days,
  formats,
  conditions,
  rankOf,
  fees,
  notices,
  noticeOf,
  sitesOnly,
  newsOnly,
  newsTopics,
} from "./TaskEditor";
import { studyLink } from "./ResearchSpace";
import {
  Evidence,
  SiteCompare,
  isNewPublication,
  PublicationMarker,
} from "./Research";
import { QuoteMovement, isQuoteChange } from "./QuoteMovement";
import "./tasks.css";

const states = {
  draft: "Черновик",
  active: "Включено",
  paused: "На паузе",
  blocked: "Нужно исправить",
  running: "В работе",
  completed: "Выполнено",
  archived: "В архиве",
  failed: "Ошибка",
  cancelled: "Остановлено",
  queued: "В очереди",
  partial: "С пробелами",
  done: "Готово",
};
const actions = {
  draft: "Сохранён черновик",
  confirm: "Подтверждение",
  resume: "Возобновление",
  pause: "Пауза",
  run: "Ручной запуск",
  archive: "Перенос в архив",
};
const stamp = (s, zone = "Europe/Moscow") =>
  new Date(s * 1000).toLocaleString("ru-RU", {
    timeZone: zone,
    dateStyle: "medium",
    timeStyle: "short",
  });
const frequency = (w) =>
  w.kind === "event"
    ? "Каждые " + w.interval + " мин"
    : w.kind === "once"
      ? "Однократно"
      : (w.days.length === 7
          ? "Ежедневно"
          : w.days.map((i) => days[i]).join(", ")) +
        " в " +
        w.clock;
const link = (team, key = "", run = "") => {
  const q = new URLSearchParams();
  if (team) q.set("team", team);
  if (key) q.set("task", key);
  if (run) q.set("run", run);
  return "#tasks" + (q.size ? "?" + q : "");
};
const approved = (x) => /^[0-9a-f]{32}$/.test(x || "");
const active = (x) =>
  x?.history?.some((r) => r.status === "running") || x?.status === "running";
function Status({ value }) {
  return <span className={"taskState " + value}>{states[value] || value}</span>;
}

function SelectionPanel({
  active,
  onChange,
  label,
  total,
  size,
  description,
  children,
}) {
  return (
    <div className="taskNews">
      <button type="button" aria-pressed={active} onClick={onChange}>
        {active ? (
          <Check size={16} aria-hidden />
        ) : (
          <ListFilter size={16} aria-hidden />
        )}
        {label}
      </button>
      <span role="status">
        {description} · {size}
        {total > size ? " из " + total : ""}
      </span>
      <small>{children}</small>
    </div>
  );
}
export function Delivered({ run, format, team }) {
  const [filters, setFilters] = useState({});
  const [data, read] = useState([]);
  const [error, fail] = useState("");
  const { bankName } = useApp();
  useEffect(() => {
    let live = true;
    if (run.status !== "running" && run.studies.length)
      Promise.all(run.studies.map((x) => api("research/" + x.study)))
        .then((items) => {
          if (live) {
            fail("");
            read(items);
          }
        })
        .catch((e) => {
          if (live) {
            read([]);
            fail(e.message);
          }
        });
    return () => {
      live = false;
    };
  }, [run]);
  return (
    <div className="taskDelivery">
      {error && (
        <p className="rsError" role="alert">
          {error}
        </p>
      )}
      {run.studies.map((s, i) => {
        const r = data[i]?.id === s.study ? data[i] : null;
        const placement = r?.outputs.find((x) => x.tool === "placement");
        const all =
          r?.outputs.flatMap((x) => {
            if (x.tool === "placement")
              return x.items.concat(x.quoteMore || []);
            if (x.tool === "changes")
              return x.items.concat(x.transitionMore || []);
            if (x.tool === "rates") return x.items.concat(x.rateMore || []);
            return x.items;
          }) || [];
        const fresh = all.filter(isNewPublication);
        const total = Math.max(
          fresh.length,
          r?.outputs.find((o) => o.tool === "news")?.newPublications || 0,
        );
        const changes = all.filter(isQuoteChange);
        const quoteTotal = Math.max(
          changes.length,
          placement?.quoteChanges || 0,
        );
        const amendments = all.filter(isNewTransition);
        const feeChanges = r?.outputs.find((row) => row.tool === "changes");
        const amendmentTotal = Math.max(
          amendments.length,
          feeChanges?.newTransitions || 0,
        );
        const activeFees = r?.outputs.find((row) => row.tool === "rates");
        const updated = all.filter(isRateChange);
        const rateTotal = Math.max(
          updated.length,
          activeFees?.rateChanges || 0,
        );
        const selection = filters[s.study];
        const options = {
          news: fresh,
          quotes: changes,
          changes: amendments,
          rates: updated,
        };
        const filtered = !!options[selection]?.length;
        const matches = filtered ? options[selection] : all;
        const news = selection === "news";
        const quotes = selection === "quotes";
        const rko = selection === "changes";
        const toggle = (type) =>
          setFilters((before) => ({
            ...before,
            [s.study]: before[s.study] === type ? null : type,
          }));
        return (
          <section key={s.study}>
            <div className="taskHeading">
              <h3>{products[s.product] || "Исследование"}</h3>
              <a href={studyLink(team, s.study)}>
                Открыть исследование <ArrowRight size={14} />
              </a>
            </div>
            {r?.note && <p className="rsNote">{r.note}</p>}
            {r?.report ? (
              <>
                <p>{r.report.title}</p>
                {!!placement?.unconfirmedBanks?.length && (
                  <p className="rsNote">
                    Нет подтверждённого расчёта ·{" "}
                    {placement.unconfirmedBanks
                      .map((bank) => bankName(bank))
                      .join(", ")}
                  </p>
                )}
                {!!feeChanges?.unverifiedTransitions && (
                  <p className="rsNote">
                    Изменений РКО на сверке · {feeChanges.unverifiedTransitions}
                    . Они не учитываются в уведомлениях.
                  </p>
                )}
                {!!activeFees?.unconfirmedBanks?.length && (
                  <p className="rsNote">
                    Нет подтверждённых условий РКО ·{" "}
                    {activeFees.unconfirmedBanks
                      .map((code) => bankName(code))
                      .join(", ")}
                  </p>
                )}
                {!!activeFees?.missingRates && (
                  <p className="rsNote">
                    Не удалось повторно проверить · {activeFees.missingRates}.
                    Сохранили предыдущие значения.
                  </p>
                )}
                {!!updated.length && (
                  <SelectionPanel
                    active={selection === "rates"}
                    onChange={() => toggle("rates")}
                    label="Только изменения действующих условий"
                    total={rateTotal}
                    size={updated.length}
                    description="Новых и изменившихся условий РКО"
                  >
                    Сравниваем с последней успешной проверкой каждого условия в
                    этом задании.
                    {rateTotal > updated.length &&
                      " Чтобы увидеть остальные, уточните банк, регион или услугу."}
                  </SelectionPanel>
                )}
                {!!amendments.length && (
                  <SelectionPanel
                    active={rko}
                    onChange={() => toggle("changes")}
                    label="Только новые изменения РКО"
                    total={amendmentTotal}
                    size={amendments.length}
                    description="Изменений РКО"
                  >
                    Задание впервые обнаружило эти изменения. Сверьте даты
                    действия и обе редакции условий.
                  </SelectionPanel>
                )}
                {!!fresh.length && (
                  <SelectionPanel
                    active={news}
                    onChange={() => toggle("news")}
                    label="Только новые публикации"
                    total={total}
                    size={fresh.length}
                    description={news ? "Показаны новые" : "Новые в отчёте"}
                  >
                    Агент впервые нашёл эти материалы или их обновления при этой
                    проверке. Источник мог опубликовать их раньше.
                  </SelectionPanel>
                )}
                {!!changes.length && (
                  <SelectionPanel
                    active={quotes}
                    onChange={() => toggle("quotes")}
                    label="Только изменения расчёта"
                    total={quoteTotal}
                    size={changes.length}
                    description="Предложений с изменениями"
                  >
                    Сравниваем с прошлым подтверждённым расчётом задания. Доход
                    может меняться из-за дат размещения. Условия проверьте в
                    документе банка.
                  </SelectionPanel>
                )}
                {filtered &&
                  format !== "table" &&
                  matches.map((x, j) => <Evidence item={x} key={j} readOnly />)}
                {!filtered &&
                  r.outputs
                    .filter((x) => x.portfolio)
                    .map((o) => (
                      <PortfolioReport key={o.tool} result={o.portfolio} />
                    ))}
                {format === "table" && !!matches.length && (
                  <div className="taskTableWrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Банк</th>
                          <th>Материал</th>
                          <th>Результат</th>
                          <th>Дата</th>
                        </tr>
                      </thead>
                      <tbody>
                        {matches.map((x, k) => (
                          <tr key={k}>
                            <td>{x.bank ? bankName(x.bank) : "—"}</td>
                            <td>
                              <PublicationMarker item={x} />
                              {x.url ? (
                                <a
                                  href={x.url}
                                  target="_blank"
                                  rel="noreferrer"
                                >
                                  {x.title}
                                </a>
                              ) : (
                                x.title
                              )}
                            </td>
                            <td>
                              <TransitionIntro item={x} hideDate />
                              <QuoteMovement item={x} />
                              <RateText item={x} />
                              {isNewTransition(x) && (
                                <EditionLinks note={x.analysis} />
                              )}
                              {x.rank && <b> · Место {x.rank}</b>}
                              {x.kind === "site" && (
                                <div>
                                  <SiteCompare item={x} />
                                </div>
                              )}
                            </td>
                            <td>
                              {isNewTransition(x) && x.effective ? (
                                <>
                                  Дата начала ·{" "}
                                  {dayLabel(x.effective + "T12:00:00+03:00")}
                                </>
                              ) : (
                                x.date || "—"
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {!filtered &&
                  format === "report" &&
                  r.report.highlights.map((x) => (
                    <Evidence
                      key={x.step + "." + x.item}
                      item={r.outputs[x.step - 1].items[x.item]}
                      readOnly
                    />
                  ))}
                {!filtered &&
                  format === "brief" &&
                  r.report.highlights.slice(0, 2).map((h) => {
                    const x = r.outputs[h.step - 1].items[h.item];
                    return (
                      <p key={h.step + "." + h.item}>
                        <PublicationMarker item={x} />
                        {x.url ? (
                          <a href={x.url} target="_blank" rel="noreferrer">
                            {x.title}
                          </a>
                        ) : (
                          x.title
                        )}{" "}
                        · <RateText item={x} /> <SiteCompare item={x} />
                        <TransitionIntro item={x} />
                        {isNewTransition(x) && (
                          <EditionLinks note={x.analysis} />
                        )}
                        <QuoteMovement item={x} />
                      </p>
                    );
                  })}
                <p className="rsNext">{r.report.action}</p>
              </>
            ) : (
              <Status value={s.status} />
            )}
          </section>
        );
      })}
    </div>
  );
}

function Summary({ row, runId, busy, change, edit }) {
  const { bankName } = useApp();
  const t = row.task;
  const w = t.when;
  const latest = row.history.find((r) => r.id === runId) || row.history[0];
  function command(action) {
    if (
      action === "archive" &&
      !window.confirm(
        "Перенести задание в архив? История сохранится, новых запусков не будет.",
      )
    )
      return;
    change({ action, id: row.id, version: row.version });
  }
  return (
    <article className="taskSummary taskSurface">
      <div className="taskHeading">
        <Status value={row.status} />
        <small>
          Версия {row.version} · {row.author}
        </small>
      </div>
      <h2>{t.title}</h2>
      <p>{t.goal}</p>
      <div className="taskFacts">
        <div>
          <small>Расписание</small>
          <strong>{frequency(w)}</strong>
          <small>{w.zone}</small>
        </div>
        <div>
          <small>Следующий запуск</small>
          <strong>
            {row.next
              ? stamp(row.next, w.zone)
              : row.status === "draft"
                ? "После подтверждения"
                : "Не запланирован"}
          </strong>
        </div>
        <div>
          <small>Продукты</small>
          <strong>
            {t.products.map((p) => products[p]).join(", ") ||
              (newsOnly(t) && t.newsFilter ? "Все направления" : "Из вопроса")}
          </strong>
        </div>
        <div>
          <small>{t.group || "Банки"}</small>
          <strong>
            {t.banks.map((k) => bankName(k)).join(", ") ||
              (rankOf(t.condition?.kind) ||
              t.condition?.fee ||
              (newsOnly(t) && t.newsFilter)
                ? "Все банки"
                : "По цели исследования")}
          </strong>
        </div>
      </div>
      {t.newsFilter && (
        <p>
          Market Watch · {newsTopics[t.newsFilter.topic]}
          {t.newsFilter.phrase && " · «" + t.newsFilter.phrase + "»"}
        </p>
      )}
      {t.sources?.includes("sites") && (
        <p>Изменения на сайте · {t.query || "Все подходящие условия"}</p>
      )}
      {t.edition && <p>Сравнение сборников · {editionLabel(t.edition)}</p>}
      {!t.edition &&
        !sitesOnly(t) &&
        !newsOnly(t) &&
        t.products.some((x) => x !== "rko") && (
          <p>
            {t.products.length === 1 &&
              t.products.includes("tax") &&
              "На расчётном счёте · "}
            {Number(t.terms.amount).toLocaleString("ru-RU")} {t.terms.currency}{" "}
            · {t.products.every((x) => x === "overnight") ? 1 : t.terms.days}{" "}
            дн. · {t.terms.start || "На дату запуска"}
          </p>
        )}
      {t.products.includes("tax") &&
        (!t.sources?.length ||
          t.sources.includes("placement") ||
          !!t.terms.tax_flows?.length) && <TaxPlan terms={t.terms} />}
      <p>Уведомления · {notices[noticeOf(t)]}</p>
      {t.page && (
        <a href={t.page} target="_blank" rel="noreferrer">
          {t.page}
        </a>
      )}
      {t.condition && (
        <p>
          {conditions[t.condition.kind]}
          {t.condition.fee
            ? " · " +
              fees[t.condition.fee.service][0] +
              " · " +
              String(t.condition.threshold).replace(".", ",") +
              " " +
              fees[t.condition.fee.service][1] +
              (t.condition.fee.plan
                ? " · " + t.condition.fee.plan
                : " · Все пакеты") +
              (t.condition.fee.monthly_rub != null
                ? " · Ставка в диапазоне для " +
                  Number(t.condition.fee.monthly_rub).toLocaleString("ru-RU") +
                  " ₽ в месяц"
                : "")
            : t.condition.bank
              ? " · " +
                bankName(t.condition.bank) +
                " · " +
                String(t.condition.threshold).replace(".", ",") +
                (rankOf(t.condition.kind)
                  ? t.portfolio
                    ? " по расходам на РКО"
                    : " по доходу"
                  : " %")
              : ""}
        </p>
      )}
      <small>
        {formats[t.format]} · Шагов на продукт до {t.steps} ·{" "}
        {t.model ? "Модель и инструменты" : "Локальный поиск"}
      </small>
      {row.problem && <p className="rsError">{row.problem}</p>}
      {(row.missingSkill || row.missingConnector) && (
        <p className="rsNote">
          Часть инструментов стала недоступна. Проверьте настройки задания.
        </p>
      )}
      {row.canEdit && row.status !== "archived" && (
        <div className="taskButtons">
          {row.status !== "running" && (
            <Btn
              icon={Pencil}
              view={row.status === "draft" ? "primary" : "outlined"}
              disabled={busy}
              onClick={edit}
            >
              {row.status === "draft" ? "Открыть черновик" : "Изменить"}
            </Btn>
          )}
          {row.status === "active" && (
            <Btn
              icon={CirclePause}
              view="outlined"
              disabled={busy}
              onClick={() => command("pause")}
            >
              Приостановить
            </Btn>
          )}
          {["paused", "blocked"].includes(row.status) && (
            <Btn
              icon={Play}
              view="outlined"
              disabled={busy}
              onClick={() => command("resume")}
            >
              Возобновить
            </Btn>
          )}
          {["active", "completed", "blocked"].includes(row.status) &&
            !active(row) && (
              <Btn
                icon={Play}
                view="outlined"
                disabled={busy}
                onClick={() => command("run")}
              >
                Запустить сейчас
              </Btn>
            )}
          {row.status !== "running" && (
            <button
              className="link"
              disabled={busy}
              onClick={() => command("archive")}
            >
              <Archive size={15} /> В архив
            </button>
          )}
        </div>
      )}
      {row.status === "paused" && active(row) && (
        <small>
          Текущий запуск завершится. Чтобы его остановить, откройте
          исследование.
        </small>
      )}
      {latest && (
        <section className="taskHistory">
          <h3>История запусков</h3>
          <select
            aria-label="Результат запуска"
            value={latest.id}
            onChange={(e) => {
              location.hash = link(row.team, row.id, e.target.value);
            }}
          >
            {row.history.map((x) => (
              <option value={x.id} key={x.id}>
                {stamp(x.started, w.zone)} · {states[x.status]} · v{x.version}
              </option>
            ))}
          </select>
          <p>{latest.message || "Радар собирает материалы."}</p>
          <Delivered
            run={latest}
            team={row.team}
            format={latest.format || t.format}
            key={latest.id}
          />
        </section>
      )}
      <details className="taskMore">
        <summary>
          История изменений <ChevronDown size={16} />
        </summary>
        {row.versions.map((v) => (
          <p key={v.version}>
            v{v.version} · {actions[v.action]} · {stamp(v.created, w.zone)} ·{" "}
            {v.author}
          </p>
        ))}
      </details>
    </article>
  );
}

export default function Tasks() {
  const params = new URLSearchParams(location.hash.split("?")[1]);
  const team = params.get("team") || "";
  const [selected, select] = useState(params.get("task") || "");
  const [list, update] = useState(null),
    [row, setRow] = useState(null);
  const [voice, talk] = useState(false);
  const [prompt, type] = useState(""),
    [seed, edit] = useState(null),
    [error, fail] = useState("");
  const [busy, lock] = useState(false),
    [revision, refresh] = useState(0);
  const [archived, filter] = useState(false);
  const [feedback, tell] = useState("");
  const [tools, settings] = useState(null);
  const suffix = team ? "?team=" + encodeURIComponent(team) : "";
  useEffect(() => {
    let live = true,
      timer;
    async function read() {
      let wait = 15000;
      try {
        const [overview, rights] = await Promise.all([
          api("tasks" + suffix),
          api("research"),
        ]);
        if (!live) return;
        update(overview);
        settings(rights);
        const key =
          selected ||
          overview.items.find((x) => (x.status === "archived") === archived)
            ?.id;
        const detail = approved(key)
          ? await api(
              "tasks/" +
                key +
                (approved(params.get("run"))
                  ? "?run=" + params.get("run")
                  : ""),
            )
          : null;
        if (!live) return;
        if (detail && (detail.team || "") !== team) {
          location.hash = link(detail.team, detail.id);
          return;
        }
        setRow(detail);
        if (
          active(detail) ||
          overview.items.some(
            (x) => x.next && x.next * 1000 <= Date.now() + 10000,
          )
        )
          wait = 1700;
      } catch (e) {
        if (live) {
          fail(e.message);
          setRow(null);
          update(null);
        }
      } finally {
        if (live) timer = setTimeout(read, wait);
      }
    }
    if (!busy && !seed) read();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [team, selected, suffix, busy, seed, archived, revision]);
  function choose(id) {
    select(id);
    setRow(null);
    refresh((x) => x + 1);
    history.replaceState(null, "", link(team, id));
    fail("");
    tell("");
  }
  async function execute(data) {
    if (busy) return;
    lock(true);
    fail("");
    tell("");
    try {
      const saved = await api("tasks", data);
      type("");
      edit(null);
      if ((saved.team || "") !== team) {
        location.hash = link(saved.team, saved.id);
        return;
      }
      filter(saved.status === "archived");
      choose(saved.id);
      setRow(saved);
      tell(
        data.action === "draft"
          ? "Черновик сохранён. Запусков не будет до подтверждения."
          : data.action === "confirm"
            ? "Задание подтверждено."
            : actions[data.action],
      );
    } catch (e) {
      fail(e.message);
    } finally {
      lock(false);
    }
  }
  async function parse() {
    if (busy) return;
    lock(true);
    fail("");
    tell("");
    try {
      const task = await api("tasks/draft", { text: prompt });
      // A missing location in a natural-language draft is not a choice
      // of the example region in the visual calculator.
      if (task.portfolio && !task.area) {
        task.portfolio.terms.region = "";
      }
      edit({ task });
    } catch (e) {
      fail(e.message);
    } finally {
      lock(false);
    }
  }
  const rows =
    list?.items.filter((x) => (x.status === "archived") === archived) || [];
  return (
    <div className="rsDesk tasks">
      {!seed && (
        <div className="taskHeading">
          <label className="taskOwner">
            <ListChecks size={19} />
            <select
              value={team}
              onChange={(e) => {
                location.hash = link(e.target.value);
              }}
              aria-label="Пространство заданий"
            >
              <option value="">Личные задания</option>
              {!!team && !tools?.spaces.some((t) => t.id === team) && (
                <option value={team}>Пространство команды</option>
              )}
              {tools?.spaces.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <small>
            {team
              ? "Результаты видны участникам команды."
              : "Оповещения приходят только в Радар."}
          </small>
        </div>
      )}
      {error && (
        <div role="alert" className="rsError">
          {error}{" "}
          <button
            className="link"
            onClick={() => {
              fail("");
              refresh((x) => x + 1);
            }}
          >
            Обновить
          </button>
        </div>
      )}
      {feedback && (
        <p role="status" className="taskFeedback">
          {feedback}
        </p>
      )}
      {seed && tools ? (
        <TaskEditor
          seed={seed}
          list={tools}
          groups={list?.groups || []}
          editions={list?.editions || {}}
          team={team}
          busy={busy}
          cancel={() => {
            edit(null);
            fail("");
          }}
          save={execute}
        />
      ) : (
        <>
          {list?.canEdit && (
            <section className="taskCompose taskSurface">
              <label htmlFor="taskPrompt">Какое задание дать агенту?</label>
              <textarea
                id="taskPrompt"
                rows={2}
                maxLength={2400}
                value={prompt}
                onChange={(e) => type(e.target.value)}
                placeholder="Например, каждое утро в 9:00 сравни депозиты Сбера и ВТБ на 2 млн рублей на 30 дней"
              />
              <Dictation
                value={prompt}
                change={type}
                onBusy={talk}
                disabled={busy}
              />
              <div className="taskHeading">
                <small>
                  Сначала проверьте параметры. Агент начнёт работу после
                  подтверждения.
                </small>
                <div className="taskButtons">
                  {!!Object.keys(list.editions || {}).length && (
                    <Btn
                      view="outlined"
                      disabled={busy || voice}
                      onClick={() => {
                        fail("");
                        tell("");
                        edit({ task: editionTemplate(list.editions) });
                      }}
                    >
                      Редакции счетов
                    </Btn>
                  )}
                  <Btn
                    view="outlined"
                    icon={FilePlus2}
                    disabled={busy || voice}
                    onClick={() => {
                      fail("");
                      tell("");
                      edit({ task: initial() });
                    }}
                  >
                    Пустая форма
                  </Btn>
                  <Btn
                    view="primary"
                    icon={ArrowRight}
                    disabled={busy || voice || prompt.trim().length < 2}
                    onClick={parse}
                  >
                    Заполнить из текста
                  </Btn>
                </div>
              </div>
            </section>
          )}
          <div className="rsGrid">
            <aside className="rsList">
              <div className="taskFilters">
                {[false, true].map((k) => (
                  <button
                    key={String(k)}
                    aria-pressed={archived === k}
                    onClick={() => {
                      filter(k);
                      choose("");
                    }}
                  >
                    {k ? "Архив" : "Задания"} ·{" "}
                    {list?.items.filter((x) => (x.status === "archived") === k)
                      .length || 0}
                  </button>
                ))}
              </div>
              <div>
                {rows.map((x) => (
                  <button
                    key={x.id}
                    disabled={busy}
                    onClick={() => choose(x.id)}
                    aria-current={row?.id === x.id ? "true" : undefined}
                  >
                    <b>{x.title}</b>
                    <Status value={x.status} />
                    <small>
                      {x.next ? stamp(x.next, x.when.zone) : modes[x.when.kind]}
                    </small>
                  </button>
                ))}
              </div>
              {list && !rows.length && (
                <p>
                  {archived
                    ? "Архив пуст."
                    : "В этом пространстве пока нет заданий."}
                </p>
              )}
            </aside>
            {row ? (
              <Summary
                key={row.id}
                row={row}
                runId={params.get("run")}
                busy={busy || voice}
                change={execute}
                edit={() => {
                  fail("");
                  tell("");
                  edit(row);
                  window.scrollTo({ top: 0 });
                }}
              />
            ) : (
              <div className="rsBlank">
                <CalendarClock size={34} />
                <h2>
                  {list
                    ? "Анализ по запросу или расписанию"
                    : "Загружаем задания…"}
                </h2>
                <p>
                  После запуска можно закрыть вкладку. Радар сохранит отчёт и
                  историю проверок.
                </p>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
