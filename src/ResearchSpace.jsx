import React, { useState } from "react";
import { ChevronDown, LockKeyhole, UsersRound, Share2 } from "lucide-react";
import { Btn, api, date, useApp } from "./ui";
import "./researchSpace.css";

const roles = {
  admin: "Администратор",
  lead: "Руководитель",
  editor: "Редактор",
  observer: "Наблюдатель",
};

export function studyLink(team, key, shared = false) {
  const p = new URLSearchParams();
  if (team) p.set("team", team);
  if (key) p.set(shared ? "share" : "study", key);
  return "#research" + (p.size ? "?" + p.toString() : "");
}

export function ResearchSpace({ team, list, change, refresh }) {
  const { db } = useApp();
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const t = list?.spaces?.find((x) => x.id === team);
  async function policy(e) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    wait(true);
    fail("");
    try {
      await api("research/policy", {
        team,
        browser: form.has("browser"),
        model: form.has("model"),
        revision: t.revision,
      });
      refresh();
    } catch (e) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="spaceBar" aria-label="Область исследований">
      <div className="spaceRow">
        <label>
          {team ? <UsersRound size={18} /> : <LockKeyhole size={17} />}
          <select
            aria-label="Пространство исследований"
            value={team}
            onChange={(e) => change(e.target.value)}
          >
            <option value="">Личное пространство</option>
            {team && !t && <option value={team}>Пространство команды</option>}
            {list?.spaces.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        {t ? (
          <span>
            {roles[t.role]} ·{" "}
            {t.edit
              ? "Вопрос и результат видит вся команда."
              : "Доступны результаты команды без права запуска."}
          </span>
        ) : !team ? (
          <span>Вопрос и ход работы видны только вам.</span>
        ) : null}
      </div>
      {t && db.account.admin && (
        <details className="spacePolicy" key={team + t.revision}>
          <summary>
            Права команды <ChevronDown size={14} />
          </summary>
          <form onSubmit={policy}>
            <label>
              <input
                name="browser"
                type="checkbox"
                defaultChecked={t.browser}
              />{" "}
              Поиск в браузере
            </label>
            <label>
              <input name="model" type="checkbox" defaultChecked={t.model} />{" "}
              Настроенная модель
            </label>
            <Btn type="submit" disabled={busy} view="outlined">
              Сохранить права
            </Btn>
          </form>
          <small>
            Действуют и для уже поставленных командных заданий. При отключении
            инструмента их выполнение может остановиться.
          </small>
          {error && (
            <p className="rsError" role="alert">
              {error}
            </p>
          )}
        </details>
      )}
    </section>
  );
}

export function ShareReport({ row, spaces, refresh }) {
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  if (
    row.team ||
    row.status !== "done" ||
    (!row.destinations?.length && !row.shares?.length)
  )
    return null;
  const already = new Set(row.shares?.map((x) => x.team));
  const options = spaces.filter(
    (t) => row.destinations?.includes(t.id) && !already.has(t.id),
  );
  async function update(path, body) {
    wait(true);
    fail("");
    try {
      await api("research/" + path, body);
      refresh();
    } catch (e) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  return (
    <details className="spaceSharing">
      <summary>
        <Share2 size={16} /> Поделиться отчётом <ChevronDown size={14} />
      </summary>
      <p>
        Коллеги получат только название, вывод, выделенные фрагменты и ссылки.
        Ваш вопрос, параметры и другие исследования останутся личными.
      </p>
      {row.shares?.map((s) => (
        <div className="spaceRow" key={s.id}>
          <a href={studyLink(s.team, s.id, true)}>
            {spaces.find((t) => t.id === s.team)?.name} · {s.title}
          </a>
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={() =>
              window.confirm("Закрыть команде доступ к отчёту?") &&
              update("withdraw", { id: s.id })
            }
          >
            Закрыть доступ
          </button>
        </div>
      ))}
      {!!options.length && (
        <form
          className="rsFields"
          onSubmit={(e) => {
            e.preventDefault();
            update("share", {
              run: row.id,
              ...Object.fromEntries(new FormData(e.currentTarget)),
            });
          }}
        >
          <label>
            Команда
            <select name="team" required>
              {options.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Название для коллег
            <input name="title" required minLength={2} maxLength={150} />
          </label>
          <Btn view="primary" type="submit" disabled={busy}>
            Передать команде
          </Btn>
        </form>
      )}
      {error && (
        <p role="alert" className="rsError">
          {error}
        </p>
      )}
    </details>
  );
}

export function Report({ report: r, refresh, Evidence }) {
  const [error, fail] = useState("");
  async function withdraw() {
    if (!window.confirm("Закрыть команде доступ к отчёту?")) return;
    try {
      await api("research/withdraw", { id: r.id });
      refresh();
    } catch (e) {
      fail(e.message);
    }
  }
  return (
    <article className="rsFocus spaceReport" aria-label="Отчёт для команды">
      <header className="rsHeader">
        <span className="rsMeta">
          Отчёт от {r.author} · {date(r.created * 1000, true)} МСК
        </span>
        {r.canWithdraw && (
          <button className="link" onClick={withdraw}>
            Закрыть доступ
          </button>
        )}
      </header>
      <h2>{r.title}</h2>
      {r.partial && <p className="rsNote">Часть источников недоступна.</p>}
      <section className="rsResults">
        <p>{r.summary}</p>
        {r.evidence.map((x, i) => (
          <Evidence item={x} key={i} readOnly />
        ))}
        <p className="rsNext">{r.action}</p>
      </section>
      {error && (
        <p role="alert" className="rsError">
          {error}
        </p>
      )}
    </article>
  );
}
