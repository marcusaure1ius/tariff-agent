import React, { useEffect, useState } from "react";
import { ArrowUpRight, Check, Copy, KeyRound, ShieldX } from "lucide-react";
import { api, Btn, date } from "./ui";

const scopes = {
  data: {
    title: "Data API",
    text: "Чтение тарифов, истории, новостей и расчётов без вызова модели.",
  },
  agent: {
    title: "Agent API и данные",
    text: "Чтение данных и запуск исследований от вашего имени. В режиме radar-agent возможен расход токенов.",
  },
  mcp: {
    title: "Сервер MCP",
    text: "Внешний ассистент сможет читать опубликованные условия, историю, расчёты и новости.",
  },
};

export default function IntegrationKeys() {
  const [open, toggle] = useState(false);
  return (
    <details
      className="acBlock acKeys"
      onToggle={(e) => toggle(e.currentTarget.open)}
    >
      <summary>
        <KeyRound size={19} />
        Ключи для интеграций
      </summary>
      {open && <Manager />}
    </details>
  );
}

function Manager() {
  const [items, setItems] = useState(null);
  const [scope, choose] = useState("data");
  const [token, reveal] = useState("");
  const [copied, remember] = useState(false);
  const [limit, cap] = useState(0);
  const [pending, block] = useState(false);
  const [failed, warn] = useState("");
  const [message, notify] = useState("");
  useEffect(() => {
    let active = true;
    api("access/clients")
      .then((r) => {
        if (active) {
          setItems(r.items);
          cap(r.limit);
        }
      })
      .catch((e) => {
        if (active) warn(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  async function change(body, form) {
    if (pending) return;
    block(true);
    warn("");
    notify("");
    remember(false);
    try {
      const result = await api("access/clients", body);
      setItems(result.items);
      cap(result.limit);
      reveal(result.token || "");
      if (form) form.elements.label.value = "";
      if (!result.token) notify("Доступ по ключу закрыт.");
    } catch (e) {
      warn(e.message);
    } finally {
      block(false);
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(token);
      remember(true);
      warn("");
    } catch {
      warn("Выделите ключ и скопируйте его вручную.");
    }
  }
  return (
    <div className="acKeysBody">
      <div className="acRow">
        <p>
          У каждого приложения свой ключ. Его права зависят от вашего доступа.
        </p>
        <a href="/v1/docs" target="_blank" rel="noopener noreferrer">
          Схема API в Swagger <ArrowUpRight size={16} />
        </a>
      </div>
      {failed && (
        <div className="acError" role="alert">
          {failed}
        </div>
      )}
      {message && (
        <div className="acMessage" role="status">
          {message}
        </div>
      )}
      {items === null && !failed && <p>Загружаю ключи…</p>}
      {items && token && (
        <div className="acInvite">
          <strong>Сохраните ключ сейчас</strong>
          <small>
            После закрытия этого раздела посмотреть ключ ещё раз не получится.
            Храните его в секретах приложения.
          </small>
          <div className="acRow">
            <input
              aria-label="Новый ключ интеграции"
              value={token}
              readOnly
              autoComplete="off"
              spellCheck={false}
              onFocus={(e) => e.target.select()}
            />
            <Btn icon={copied ? Check : Copy} onClick={copy}>
              {copied ? "Скопирован" : "Скопировать ключ"}
            </Btn>
            <Btn
              onClick={() => {
                reveal("");
                warn("");
              }}
            >
              Скрыть ключ
            </Btn>
          </div>
        </div>
      )}
      {items && !token && items.length < limit && (
        <form
          autoComplete="off"
          className="acInvite"
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const data = new FormData(form);
            change(
              {
                action: "create",
                label: String(data.get("label")).trim(),
                audience: scope,
                hours: Number(data.get("hours")),
              },
              form,
            );
          }}
        >
          <div className="acRow">
            <label>
              Название интеграции
              <input
                required
                name="label"
                minLength={2}
                maxLength={70}
                placeholder="Отчёт отдела"
              />
            </label>
            <label>
              Возможности
              <select value={scope} onChange={(e) => choose(e.target.value)}>
                {Object.entries(scopes).map(([key, v]) => (
                  <option key={key} value={key}>
                    {v.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Срок действия
              <select name="hours" defaultValue="24">
                <option value="1">Час</option>
                <option value="24">Сутки</option>
                <option value="168">7 дней</option>
                <option value="720">30 дней</option>
              </select>
            </label>
            <Btn type="submit" view="primary" disabled={pending}>
              Создать ключ
            </Btn>
          </div>
          <small>
            {scopes[scope].text}{" "}
            <code>
              {location.origin}/v1{scope === "mcp" ? "/mcp" : ""}
            </code>
          </small>
        </form>
      )}
      {items && (
        <div>
          <strong>
            Действующие ключи · {items.length} из {limit}
          </strong>
          {items.length === limit && (
            <p>Чтобы создать ключ, отзовите один из действующих.</p>
          )}
          {items.map((row) => (
            <div key={row.id} className="acRow acLine">
              <div>
                <strong>{row.label}</strong>
                <small>
                  {scopes[row.audience].title} · До{" "}
                  {date(row.expires * 1000, true)} МСК
                </small>
              </div>
              <button
                type="button"
                disabled={pending}
                onClick={() => {
                  if (
                    window.confirm(
                      "Отозвать ключ «" +
                        row.label +
                        "»? Приложение потеряет доступ к данным, фоновые запросы остановятся.",
                    )
                  )
                    change({ action: "revoke", id: row.id });
                }}
              >
                <ShieldX />
                Отозвать ключ
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
