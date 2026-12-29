import React, { useState } from "react";
import { api, Btn } from "./ui";

export default function ConnectorSettings({ teams }) {
  const [list, update] = useState();
  const [error, fail] = useState("");
  const [kind, choose] = useState("resource");
  const [busy, toggle] = useState(false);
  async function reload(body) {
    if (busy) return false;
    fail("");
    toggle(true);
    try {
      update(await api("access/connectors", body));
      return true;
    } catch (e) {
      fail(e.message);
      return false;
    } finally {
      toggle(false);
    }
  }
  async function add(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const { name, team, endpoint, key, target, args } = Object.fromEntries(
      new FormData(form),
    );
    form.elements.namedItem("key").value = "";
    let parameters = {};
    if (args?.trim()) {
      try {
        parameters = JSON.parse(args);
      } catch {
        fail("Проверьте JSON с аргументами инструмента.");
        return;
      }
    }
    if (
      await reload({
        action: "add",
        name,
        team,
        link: { endpoint, kind, target, key, arguments: parameters },
      })
    ) {
      form.reset();
      choose("resource");
    }
  }
  return (
    <details
      className="acBlock acConnector"
      onToggle={(e) => {
        if (e.currentTarget.open && !list) reload();
      }}
    >
      <summary>Источники MCP</summary>
      <p>
        Выберите доверенный сервер и одну операцию чтения. Все участники команды
        получат доступ к её результату. Доступ к остальным операциям сервера
        останется закрыт.
      </p>
      {error && (
        <p role="alert" className="acError">
          {error}
        </p>
      )}
      {list?.map((row) => (
        <div className="acRow" key={row.id}>
          <div>
            <strong>{row.name}</strong>
            <small>
              {row.teamName} · {row.kind === "tool" ? "Инструмент" : "Ресурс"}
            </small>
          </div>
          <Btn
            view="outlined"
            disabled={busy}
            onClick={() => {
              if (
                window.confirm(
                  "Отозвать доступ к «" +
                    row.name +
                    "»? Ключ будет удалён, результаты станут недоступны команде.",
                )
              )
                reload({ action: "revoke", id: row.id });
            }}
          >
            Отозвать
          </Btn>
        </div>
      ))}
      <form onSubmit={add} autoComplete="off">
        <label>
          Название источника
          <input
            name="name"
            required
            maxLength={96}
            minLength={2}
            placeholder="Сводка по рынку"
          />
        </label>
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
          Адрес MCP-сервера
          <input
            name="endpoint"
            type="url"
            required
            maxLength={500}
            placeholder="https://example.org/mcp"
          />
        </label>
        <label>
          Ключ доступа
          <input
            name="key"
            type="password"
            autoComplete="new-password"
            maxLength={4096}
            placeholder="Если сервер требует Bearer"
          />
        </label>
        <label>
          Что разрешено
          <select value={kind} onChange={(e) => choose(e.target.value)}>
            <option value="resource">Прочитать ресурс</option>
            <option value="tool">Вызвать инструмент чтения</option>
          </select>
        </label>
        <label>
          {kind === "tool" ? "Имя инструмента" : "URI ресурса"}
          <input
            name="target"
            key={kind}
            required
            maxLength={600}
            placeholder={
              kind === "tool" ? "lookup_deposit" : "radar://market/brief"
            }
          />
        </label>
        {kind === "tool" && (
          <label>
            Фиксированные аргументы в JSON
            <textarea name="args" defaultValue="{}" rows={3} maxLength={4096} />
            <small>
              Сервер должен объявить операцию как доступную только для чтения.
              Проверьте её назначение перед подключением.
            </small>
          </label>
        )}
        <Btn
          type="submit"
          view="primary"
          loading={busy}
          disabled={busy || !list}
        >
          Дать доступ команде
        </Btn>
      </form>
    </details>
  );
}
