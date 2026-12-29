import React, { useState } from "react";
import { BookOpenCheck, ChevronDown, Plus, RotateCcw } from "lucide-react";
import { api, Btn, useApp } from "./ui";
import "./bookSkills.css";

const percent = (n) =>
  n === null
    ? "—"
    : (n * 100).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + "%";
const split = (text) =>
  text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);

function Evaluation({ trial }) {
  const { score, baseline } = trial;
  const metrics = [
    ["Документы", "documents"],
    ["Найдено верно", "correct"],
    ["Ошибки", "errors"],
    ["Полнота", "coverage", percent],
    ["Точность", "precision", percent],
    ["Страниц или строк", "pages"],
    ["Время поиска, мс", "elapsedMs"],
    ["Токены", "tokens"],
  ];
  return (
    <section className="bkMetrics">
      <div>
        <span>Сверка на выборке</span>
        <span>{trial.comparedWith ? "v" + trial.comparedWith : "Было"}</span>
        <span>{trial.edition ? "v" + trial.edition : "Проверка"}</span>
      </div>
      {metrics.map(([title, k, render = (v) => v]) => (
        <div key={k}>
          <span>{title}</span>
          <span>{baseline ? render(baseline[k]) : "—"}</span>
          <b>{render(score[k])}</b>
        </div>
      ))}
      <small>
        Совпадения с контрольной фразой в сохранённых документах. Время измерено
        без загрузки файлов. За пределами выборки · {trial.omitted}.
      </small>
      {trial.advice?.map((hint) => (
        <p key={hint} className="rsNote">
          {hint}
        </p>
      ))}
      {score.cases
        .filter((x) => !x.correct)
        .map((x) => (
          <p key={x.doc} className="rsNote">
            {x.found ? "Найден другой фрагмент" : "Пропущено"} ·{" "}
            <a href={"/api/file/" + x.doc} target="_blank" rel="noreferrer">
              {x.title}
            </a>
            {x.location ? " · " + x.location : ""}
          </p>
        ))}
      {trial.proof?.map((x) => (
        <blockquote key={x.doc}>
          {x.text}
          <a href={x.url} target="_blank" rel="noreferrer">
            {x.title} · {x.location}
          </a>
        </blockquote>
      ))}
    </section>
  );
}

function Editor({ teams, busy, save, source, cancel }) {
  const { db } = useApp();
  const rule = source?.versions?.[0]?.rule || {};
  async function submit(e) {
    e.preventDefault();
    const p = Object.fromEntries(new FormData(e.currentTarget));
    await save({
      skill: source?.id,
      bank: source?.bank || p.bank,
      team: source?.team || p.team,
      name: source?.name || p.name,
      expected: source?.expected || p.expected,
      rule: {
        file: p.file,
        section: p.section,
        phrases: split(p.phrases),
        require: split(p.require),
        exclude: split(p.exclude),
      },
    });
  }
  return (
    <form className="bkEdit" onSubmit={submit}>
      <h3>{source ? "Новая версия · " + source.name : "Новый навык чтения"}</h3>
      <div className="rsFields">
        {!source && (
          <>
            <label>
              Команда
              <select name="team">
                {teams.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Банк
              <select name="bank">
                {Object.entries(db.banks).map(([k, [name]]) => (
                  <option key={k} value={k}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Название
              <input
                name="name"
                required
                minLength={2}
                maxLength={90}
                placeholder="Комиссия за перевод ЮЛ"
              />
            </label>
          </>
        )}
        <label>
          Название или адрес файла
          <input
            name="file"
            maxLength={140}
            defaultValue={rule.file}
            placeholder="Часть названия"
          />
        </label>
        <label>
          Страница или лист
          <input
            name="section"
            maxLength={105}
            defaultValue={rule.section}
            placeholder="Например, Лист 1"
          />
        </label>
      </div>
      <p>
        Проверяем текст без учёта регистра и различия между «е» и «ё». Каждую
        фразу напишите на отдельной строке.
      </p>
      <div className="rsFields">
        <label>
          Найти любую из фраз
          <textarea
            rows={3}
            name="phrases"
            required
            maxLength={900}
            defaultValue={rule.phrases?.join("\n")}
            placeholder="Переводы физическим лицам"
          />
        </label>
        <label>
          Рядом должны быть
          <textarea
            rows={3}
            name="require"
            maxLength={700}
            defaultValue={rule.require?.join("\n")}
            placeholder="Сверх лимита"
          />
        </label>
        <label>
          Пропустить, если рядом
          <textarea
            rows={3}
            name="exclude"
            maxLength={700}
            defaultValue={rule.exclude?.join("\n")}
            placeholder="Архивные условия"
          />
        </label>
      </div>
      <label>
        Контрольная фраза из нужного фрагмента
        <input
          name="expected"
          minLength={4}
          maxLength={150}
          required
          defaultValue={source?.expected}
          readOnly={!!source}
          placeholder="Цитата из проверенного документа"
        />
      </label>
      <small>
        До 24 последних действующих документов банка. Поиск должен вернуть
        нужное место во всех документах с контрольной фразой. Лишнее совпадение
        тоже считается ошибкой. Для следующих версий выборка сохранится.
      </small>
      <div className="bkActions">
        <Btn type="submit" loading={busy} view="primary">
          Проверить версию
        </Btn>
        <Btn type="button" disabled={busy} view="outlined" onClick={cancel}>
          Отменить
        </Btn>
      </div>
    </form>
  );
}

export default function BookSkills({ onChange, team }) {
  const { db } = useApp();
  const [data, update] = useState();
  const [busy, toggle] = useState(false);
  const [error, fail] = useState("");
  const [editing, edit] = useState(false);
  const [notice, tell] = useState("");
  const [show, expand] = useState("");
  async function reload(path, params) {
    if (busy) return;
    toggle(true);
    fail("");
    tell("");
    try {
      if (path) {
        const change = await api("skills/" + path, params);
        if (path === "trial") {
          expand(change.skill + "-" + change.edition);
          edit(false);
          tell(
            change.trial.score.errors
              ? "Версия сохранена с ошибками. Измените правило и проверьте снова."
              : "Контрольные фрагменты найдены. Версию можно принять.",
          );
        } else if (path === "replay") {
          expand(params.skill + "-" + params.edition);
          tell(
            change.regressed
              ? "У действующего правила больше ошибок. Проверьте различия перед возвратом версии."
              : "Сравнение на текущих документах готово.",
          );
        } else
          tell(
            path === "disable"
              ? "Навык отключён. Подсказки о страницах удалены."
              : "Действует версия " + params.edition + ".",
          );
        onChange();
      }
      const current = await api("skills");
      update(
        team
          ? {
              teams: current.teams.filter((t) => t.id === team),
              items: current.items.filter((item) => item.team === team),
            }
          : current,
      );
    } catch (e) {
      update(null);
      fail(e.message);
    } finally {
      toggle(false);
    }
  }
  const editors = data?.teams.filter((t) => t.edit) || [];
  return (
    <details
      className="bkBox"
      onToggle={(e) => {
        if (e.target === e.currentTarget && e.currentTarget.open) reload();
      }}
    >
      <summary>
        <BookOpenCheck size={19} /> Навыки чтения сборников{" "}
        <ChevronDown size={17} />
      </summary>
      <div className="bkContent">
        <p>
          Команда может научить агента находить конкретную строку в новых
          редакциях. Одобренный навык выбирается в параметрах исследования.
        </p>
        {notice && <p role="status">{notice}</p>}
        {error && (
          <p role="alert" className="rsError">
            {error}
          </p>
        )}
        {busy && <small>Проверяем данные…</small>}
        {!!editors.length && !editing && (
          <div>
            <Btn
              icon={Plus}
              view="outlined"
              disabled={busy}
              onClick={() => edit(true)}
            >
              Создать навык
            </Btn>
          </div>
        )}
        {editing && (
          <Editor
            key={editing.id || "new"}
            source={editing === true ? null : editing}
            busy={busy}
            teams={editors}
            save={(p) => reload("trial", p)}
            cancel={() => edit(false)}
          />
        )}
        {data?.items.length === 0 && !editing && (
          <small>В ваших командах пока нет навыков чтения.</small>
        )}
        {data?.items.map((s) => {
          const team = data.teams.find((t) => t.id === s.team);
          return (
            <article className="bkSkill" key={s.id}>
              <h3>{s.name}</h3>
              <small>
                {team?.name} · {db.banks[s.bank]?.[0] || s.bank} ·{" "}
                {s.disabled
                  ? "Отключён"
                  : s.active
                    ? "Действует v" + s.active
                    : "Ожидает проверки"}
              </small>
              <p>Контрольная фраза · «{s.expected}»</p>
              {s.versions.map((v) => {
                const id = s.id + "-" + v.edition;
                const current = !s.disabled && s.active === v.edition;
                const tested = v.trial.score;
                const outdated = !v.accepted && v.base !== s.active;
                return (
                  <div className="bkVersion" key={v.edition}>
                    <button
                      type="button"
                      aria-expanded={id === show}
                      className="bkExpand"
                      onClick={() => expand(id === show ? "" : id)}
                    >
                      <strong>v{v.edition}</strong>
                      <span>
                        {current
                          ? "В работе"
                          : outdated
                            ? "Повторите проверку"
                            : v.accepted
                              ? "Принята ранее"
                              : tested.errors
                                ? "Ошибок · " + tested.errors
                                : "Проверена"}
                      </span>
                      <span>
                        {tested.correct} из {tested.positive} фрагм.
                      </span>
                      <ChevronDown size={17} />
                    </button>
                    {id === show && (
                      <div className="bkDetail">
                        <p>Искать · {v.rule.phrases.join(" / ")}</p>
                        {[
                          ["Файл", v.rule.file],
                          ["Страница", v.rule.section],
                          ["Рядом", v.rule.require.join(", ")],
                          ["Исключить", v.rule.exclude.join(", ")],
                        ]
                          .filter((p) => p[1])
                          .map(([name, value]) => (
                            <p key={name}>
                              {name} · {value}
                            </p>
                          ))}
                        <p>
                          Память · редакций {v.memory.remembered}, из них без
                          совпадения {v.memory.misses}. Обращений к документам ·{" "}
                          {v.memory.readings}.
                        </p>
                        <Evaluation trial={v.trial} />
                        {!!s.active &&
                          !s.disabled &&
                          !current &&
                          v.accepted && (
                            <>
                              {v.replay && (
                                <section className="bkReplay">
                                  <b>Сравнение на текущих документах</b>
                                  <small>
                                    {new Date(
                                      v.replay.checked * 1000,
                                    ).toLocaleString("ru-RU", {
                                      timeZone: "Europe/Moscow",
                                    })}{" "}
                                    МСК · Новых или изменившихся редакций{" "}
                                    {v.replay.fresh}
                                  </small>
                                  {v.replay.regressed && (
                                    <p className="rsNote">
                                      В v{s.active} больше ошибок, чем в v
                                      {v.edition}.{" "}
                                      {v.replay.baseline.errors
                                        ? "В обеих версиях есть ошибки. Проверьте правило перед принятием решения."
                                        : "Вернитесь к v" +
                                          v.edition +
                                          " или измените правило."}
                                    </p>
                                  )}
                                  <Evaluation trial={v.replay} />
                                </section>
                              )}
                              {team?.edit && (
                                <Btn
                                  view="outlined"
                                  disabled={busy}
                                  onClick={() =>
                                    reload("replay", {
                                      skill: s.id,
                                      edition: v.edition,
                                      expectedActive: s.active,
                                    })
                                  }
                                >
                                  Сравнить с v{s.active} на текущих документах
                                </Btn>
                              )}
                            </>
                          )}
                        {!current &&
                          !outdated &&
                          !tested.errors &&
                          team?.manage && (
                            <div>
                              <Btn
                                view="primary"
                                icon={v.accepted ? RotateCcw : undefined}
                                disabled={busy}
                                onClick={() =>
                                  reload("activate", {
                                    skill: s.id,
                                    edition: v.edition,
                                    expectedActive: s.active || 0,
                                  })
                                }
                              >
                                {v.accepted
                                  ? "Вернуть версию"
                                  : "Принять версию"}{" "}
                                {v.edition}
                              </Btn>
                            </div>
                          )}
                      </div>
                    )}
                  </div>
                );
              })}
              <div className="bkActions">
                {team?.edit && (
                  <Btn
                    view="outlined"
                    disabled={busy || !!editing}
                    onClick={() => {
                      edit(s);
                      document
                        .querySelector(".bkBox")
                        ?.scrollIntoView({ block: "start" });
                    }}
                  >
                    Изменить правило
                  </Btn>
                )}
                {team?.manage && !s.disabled && !!s.active && (
                  <Btn
                    view="outlined"
                    disabled={busy}
                    onClick={() => {
                      if (
                        window.confirm(
                          "Отключить навык и очистить его память о страницах?",
                        )
                      )
                        reload("disable", { skill: s.id });
                    }}
                  >
                    Отключить навык
                  </Btn>
                )}
              </div>
            </article>
          );
        })}
      </div>
    </details>
  );
}
