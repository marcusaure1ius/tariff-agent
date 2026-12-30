import React, { useState, useEffect } from "react";
import { Check, Plus, Pencil, Archive, X } from "lucide-react";
import { api, Btn, useApp, Select } from "./ui";

export function useDirectory(team = "", enabled = true) {
  const [state, save] = useState(null);
  const [retry, again] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const request = new AbortController();
    const url =
      "comparison-groups" + (team ? "?team=" + encodeURIComponent(team) : "");
    api(url, null, request.signal)
      .then((value) => {
        if (!request.signal.aborted) save({ ...value, team, retry });
      })
      .catch((e) => {
        if (!request.signal.aborted)
          save({ team, retry, error: e.message, groups: [], teams: [] });
      });
    return () => request.abort();
  }, [retry, team, enabled]);
  const current =
    enabled && state?.team === team && state.retry === retry
      ? state
      : { groups: [], teams: [], loading: enabled };
  return { ...current, reload: () => again((x) => x + 1) };
}

export function useGroup(defaultGroup = "market") {
  const params = new URLSearchParams(location.hash.split("?")[1]);
  const [team, scope] = useState(params.get("space") || "");
  const [key, select] = useState(params.get("cohort") || defaultGroup);
  const directory = useDirectory(team);
  const group = directory.groups.find((g) => g.id === key);
  function changeSpace(space) {
    scope(space);
    select(defaultGroup);
  }
  return { ...directory, team, changeSpace, group, key, select };
}

export function groupLink(page, set) {
  const params = new URLSearchParams();
  if (set.group) params.set("cohort", set.group.id);
  if (set.team) params.set("space", set.team);
  return "#" + page + (params.size ? "?" + params : "");
}

function GroupEditor({ directory: d, original, close }) {
  const { db, bankName } = useApp();
  const [name, rename] = useState(original?.name || "");
  const [banks, choose] = useState(
    original?.banks || d.group?.banks || ["alfa"],
  );
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const [removing, archive] = useState(false);
  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    wait(true);
    fail("");
    try {
      const result = await api("comparison-groups", {
        action: removing ? "archive" : "save",
        team: d.team || null,
        id: original?.id || null,
        version: original?.version || 0,
        name,
        banks,
      });
      d.select(removing ? "market" : result.id);
      d.reload();
      close();
    } catch (e) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  return (
    <form className="ixGroupEdit" onSubmit={submit}>
      <div className="ixRow">
        <h3>
          {removing
            ? "Убрать группу из списка?"
            : original
              ? "Изменить состав"
              : "Новая группа сравнения"}
        </h3>
        <button
          type="button"
          aria-label="Закрыть редактор группы"
          disabled={busy}
          onClick={close}
        >
          <X size={20} />
        </button>
      </div>
      {removing ? (
        <p>
          Группа «{original.name}» исчезнет из списка. В готовых отчётах и
          заданиях сохранится выбранный ранее состав.
        </p>
      ) : (
        <>
          <div className="ixRow">
            <label className="ixField ixGrow">
              Название группы
              <input
                required
                value={name}
                maxLength={90}
                minLength={2}
                onChange={(e) => rename(e.target.value)}
                placeholder="Например, банки для продавцов"
              />
            </label>
            <button
              className="link"
              type="button"
              onClick={() => choose(["alfa"])}
            >
              Снять выбор конкурентов
            </button>
          </div>
          <div className="ixChecks">
            {Object.keys(db.banks).map((k) => (
              <label key={k}>
                <input
                  type="checkbox"
                  disabled={k === "alfa"}
                  checked={banks.includes(k)}
                  onChange={(e) =>
                    choose(
                      e.target.checked
                        ? [...banks, k]
                        : banks.filter((x) => x !== k),
                    )
                  }
                />
                {bankName(k)}
              </label>
            ))}
          </div>
          <small>
            {d.team
              ? "Группа будет видна участникам команды."
              : "Группа доступна только вам."}{" "}
            Изменения в справочнике сохраняют исходный состав уже созданных
            заданий.
          </small>
        </>
      )}
      {error && (
        <div role="alert" className="ixError">
          {error}
        </div>
      )}
      <div className="ixBtns">
        <Btn
          type="submit"
          icon={removing ? Archive : Check}
          disabled={
            busy || (!removing && (banks.length < 2 || name.trim().length < 2))
          }
        >
          {removing ? "Подтвердить удаление" : "Сохранить группу"}
        </Btn>
        <Btn
          type="button"
          view="outlined"
          disabled={busy}
          onClick={removing ? () => archive(false) : close}
        >
          Отмена
        </Btn>
        {original && !removing && (
          <button
            type="button"
            className="ixDanger"
            disabled={busy}
            onClick={() => archive(true)}
          >
            В архив
          </button>
        )}
      </div>
    </form>
  );
}

export function GroupPicker({
  directory: d,
  edit = false,
  allowEmpty = "",
  label = "Группа сравнения",
  extra = {},
  onChange,
  asAlfa = false,
}) {
  const [editing, setEditing] = useState(null);
  const choose = (id) => {
    setEditing(null);
    d.select(id);
    onChange?.(id);
  };
  if (d.error)
    return (
      <div className="ixError" role="alert">
        {d.error}{" "}
        <button type="button" className="link" onClick={d.reload}>
          Обновить
        </button>{" "}
        {d.team && (
          <button
            type="button"
            className="link"
            onClick={() => d.changeSpace("")}
          >
            Мои группы
          </button>
        )}
      </div>
    );
  const missing =
    d.key && !d.group && !Object.hasOwn(extra, d.key) && !d.loading;
  return (
    <>
      <div className="ixGroupBar">
        {(d.teams?.length > 0 || d.team) && (
          <label className="ixField">
            Пространство групп
            <select
              value={d.team}
              onChange={(e) => {
                setEditing(null);
                d.changeSpace(e.target.value);
                onChange?.("");
              }}
            >
              <option value="">Личное</option>
              {d.teams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {asAlfa ? (
          <Select
            label={label}
            value={d.key}
            options={{
              ...extra,
              ...Object.fromEntries(
                d.groups.map((g) => [g.id, g.name + " · " + g.banks.length]),
              ),
            }}
            onChange={choose}
          />
        ) : (
          <label className="ixField ixGrow">
            {label}
            <select
              aria-label={label}
              value={d.key}
              disabled={d.loading}
              onChange={(e) => choose(e.target.value)}
            >
              {d.loading ? (
                <option value={d.key}>Загружаю группы…</option>
              ) : (
                <>
                  {missing && (
                    <option disabled value={d.key}>
                      Группа недоступна
                    </option>
                  )}
                  {allowEmpty && <option value="">{allowEmpty}</option>}
                  {Object.entries(extra).map(([id, title]) => (
                    <option key={id} value={id}>
                      {title}
                    </option>
                  ))}
                  {d.groups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.name} · {g.banks.length}
                    </option>
                  ))}
                </>
              )}
            </select>
          </label>
        )}
        {edit && d.canEdit && (
          <>
            <Btn
              type="button"
              view="outlined"
              icon={Plus}
              onClick={() => setEditing({})}
            >
              Создать группу
            </Btn>
            {d.group?.version && (
              <Btn
                type="button"
                view="outlined"
                icon={Pencil}
                onClick={() => setEditing({ original: d.group })}
              >
                Изменить
              </Btn>
            )}
          </>
        )}
      </div>
      {missing && (
        <p role="alert" className="ixError">
          Группа недоступна. Выберите другую группу для расчёта.
        </p>
      )}
      {editing && d.canEdit && (
        <GroupEditor
          key={d.team + ":" + d.key + ":" + (editing.original?.version || 0)}
          directory={d}
          original={editing.original}
          close={() => setEditing(null)}
        />
      )}
    </>
  );
}
