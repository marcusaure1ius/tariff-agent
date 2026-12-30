import React, { useEffect, useState } from "react";
import {
  Copy,
  Check,
  UserRoundPlus,
  LockKeyhole,
  CircleUserRound,
  Link2Off,
} from "lucide-react";
import { api, Panel, Btn, date } from "./ui";
import ConnectorSettings from "./ConnectorSettings";
import IntegrationKeys from "./IntegrationKeys";
import ModelSettings from "./ModelSettings";
import "./account.css";

function InviteForm({ team, roles, admin, busy, issue, link }) {
  const [role, setRole] = useState("observer");
  const [copied, setCopied] = useState(false);
  const [fail, failed] = useState(false);
  const url = link && location.origin + link.path;
  return (
    <div className="acInvite">
      <div className="acRow">
        <label>
          Роль сотрудника
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            {Object.entries(roles)
              .filter(([id]) => admin || id !== "lead")
              .map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
          </select>
        </label>
        <Btn
          view="primary"
          icon={UserRoundPlus}
          disabled={busy}
          onClick={() => {
            setCopied(false);
            failed(false);
            issue("invitations", { team: team.id, role });
          }}
        >
          Создать ссылку
        </Btn>
      </div>
      <p>
        {role === "observer"
          ? "Сможет читать отчёты команды."
          : role === "editor"
            ? "Сможет создавать и запускать командные задания."
            : "Сможет управлять участниками и заданиями команды."}
      </p>
      {link && (
        <div className="acLink" role="status">
          <b>Ссылка действует до {date(link.expires * 1000, true)} МСК</b>
          <p>
            Отправьте её одному сотруднику. После закрытия панели скопировать
            эту ссылку снова не получится.
          </p>
          <div className="acRow">
            <input
              readOnly
              value={url}
              aria-label="Одноразовая ссылка"
              onFocus={(e) => e.target.select()}
            />
            <button
              type="button"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(url);
                  setCopied(true);
                  failed(false);
                } catch {
                  failed(true);
                }
              }}
            >
              {copied ? <Check /> : <Copy />}
              {copied ? "Скопировано" : "Копировать"}
            </button>
          </div>
          {fail && <p>Выделите ссылку и скопируйте вручную.</p>}
        </div>
      )}
    </div>
  );
}

function CredentialForm({ run, busy }) {
  return (
    <details className="acBlock">
      <summary>
        <LockKeyhole size={17} />
        Сменить пароль
      </summary>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = Object.fromEntries(new FormData(form));
          if (await run("password", data)) form.reset();
        }}
      >
        <label>
          Текущий пароль
          <input
            type="password"
            required
            autoComplete="current-password"
            name="previous"
            maxLength={256}
          />
        </label>
        <label>
          Новый пароль
          <input
            type="password"
            required
            autoComplete="new-password"
            name="password"
            minLength={15}
            maxLength={256}
          />
        </label>
        <p>Минимум 15 символов. Сеансы на других устройствах завершатся.</p>
        <Btn view="secondary" disabled={busy} type="submit">
          Сохранить пароль
        </Btn>
      </form>
    </details>
  );
}

function Members({ team, data, run, busy }) {
  const { roles, user, accounts } = data;
  const available = accounts?.filter(
    (a) => a.active && !team.members.some((m) => m.id === a.id),
  );
  return (
    <>
      {!!team.invitations.length && (
        <>
          <h3>Ожидают приглашения</h3>
          {team.invitations.map((item) => (
            <div className="acRow acLine" key={item.id}>
              <div>
                <b>{roles[item.role]}</b>
                <small>До {date(item.expires * 1000, true)} МСК</small>
              </div>
              <button
                disabled={busy}
                onClick={() => run("revoke", { id: item.id })}
              >
                <Link2Off />
                Отозвать
              </button>
            </div>
          ))}
        </>
      )}
      <h3>Участники · {team.members.length}</h3>
      {team.members.map((m) => (
        <div key={m.id} className="acRow acLine">
          <div>
            <b>{m.name}</b>
            <small>
              {m.login}
              {!m.active && " · доступ закрыт"}
            </small>
          </div>
          {(user.admin || m.role !== "lead") && m.active ? (
            <select
              value={m.role}
              aria-label={"Роль " + m.login}
              disabled={busy}
              onChange={(e) => {
                const role = e.target.value || null;
                if (
                  !role &&
                  !window.confirm(
                    "Удалить участника из пространства «" + team.name + "»?",
                  )
                )
                  return;
                run("membership", { account: m.id, team: team.id, role });
              }}
            >
              {Object.entries(roles)
                .filter(([id]) => user.admin || id !== "lead")
                .map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              <option value="">Убрать из команды</option>
            </select>
          ) : (
            <span>{roles[m.role]}</span>
          )}
        </div>
      ))}
      {!!available?.length && (
        <details className="acBlock">
          <summary>Добавить действующего сотрудника</summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run("membership", {
                team: team.id,
                ...Object.fromEntries(new FormData(e.currentTarget)),
              });
            }}
          >
            <label>
              Учётная запись
              <select name="account">
                {available.map((a) => (
                  <option value={a.id} key={a.id}>
                    {a.name} · {a.login}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Назначить роль
              <select name="role" defaultValue="observer">
                {Object.entries(roles).map(([id, name]) => (
                  <option value={id} key={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <Btn type="submit" view="secondary" disabled={busy}>
              Добавить
            </Btn>
          </form>
        </details>
      )}
    </>
  );
}

export function AccountPanel() {
  const [data, setData] = useState();
  const [selected, select] = useState("");
  const [error, fail] = useState("");
  const [message, notify] = useState("");
  const [link, setLink] = useState(null);
  const [busy, block] = useState(false);
  useEffect(() => {
    let active = true;
    api("access")
      .then((r) => {
        if (active) setData(r);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  function choose(id) {
    select(id);
    setLink(null);
    notify("");
    fail("");
  }
  async function run(method, body) {
    if (busy) return false;
    block(true);
    fail("");
    notify("");
    try {
      const result = await api("access/" + method, body);
      if (method === "invitations") setLink(result);
      else if (method === "revoke" && body.id === link?.id) setLink(null);
      else if (method === "teams") choose(result.id);
      if (method !== "invitations")
        notify(
          method === "password" ? "Пароль изменён" : "Изменения сохранены",
        );
      setData(await api("access"));
      return true;
    } catch (e) {
      fail(e.message);
      return false;
    } finally {
      block(false);
    }
  }
  const team = data?.teams.find((t) => t.id === selected) || data?.teams[0];
  return (
    <Panel title="Профиль и доступ">
      <div className="acPanel">
        {error && (
          <div className="acError" role="alert">
            {error}
          </div>
        )}
        {message && (
          <div className="acMessage" role="status">
            {message}
          </div>
        )}
        {!data && !error && <p>Загружаю профиль…</p>}
        {data && (
          <>
            <div className="acIdentity">
              <CircleUserRound size={38} />
              <div>
                <strong>{data.user.name}</strong>
                <small>
                  {data.user.login}
                  {data.user.admin && " · Администратор системы"}
                </small>
              </div>
            </div>
            <CredentialForm run={run} busy={busy} />
            {(team || data.user.admin) && (
              <IntegrationKeys key={data.user.id + message} />
            )}
            <h3>Рабочие пространства</h3>
            {!team && (
              <p>
                Вам доступна общая часть Радара. Для работы в команде обратитесь
                к администратору.
              </p>
            )}
            {team && (
              <section key={team.id}>
                <select
                  aria-label="Рабочее пространство"
                  value={team.id}
                  onChange={(e) => choose(e.target.value)}
                  disabled={busy}
                >
                  {data.teams.map((t) => (
                    <option value={t.id} key={t.id}>
                      {t.name}
                      {t.role ? " · " + data.roles[t.role] : ""}
                    </option>
                  ))}
                </select>
                {team.members ? (
                  <>
                    <InviteForm
                      team={team}
                      roles={data.roles}
                      admin={data.user.admin}
                      busy={busy}
                      link={link}
                      issue={run}
                    />
                    <Members team={team} data={data} run={run} busy={busy} />
                  </>
                ) : (
                  <p>
                    {team.role === "editor"
                      ? "Можно управлять заданиями команды и читать результаты."
                      : "Доступно чтение отчётов и результатов команды."}
                  </p>
                )}
              </section>
            )}
            {data.user.admin && (
              <>
                <ModelSettings />
                <ConnectorSettings teams={data.teams} />
                <details className="acBlock">
                  <summary>Создать пространство</summary>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const form = e.currentTarget;
                      if (
                        await run(
                          "teams",
                          Object.fromEntries(new FormData(form)),
                        )
                      )
                        form.reset();
                    }}
                  >
                    <label>
                      Название
                      <input
                        name="name"
                        required
                        minLength={2}
                        maxLength={64}
                      />
                    </label>
                    <Btn view="secondary" disabled={busy} type="submit">
                      Создать
                    </Btn>
                  </form>
                </details>
                <details className="acBlock">
                  <summary>Учётные записи · {data.accounts.length}</summary>
                  {data.accounts.map((a) => (
                    <div key={a.id} className="acRow acLine">
                      <div>
                        <b>{a.name}</b>
                        <small>
                          {a.login}
                          {!a.active && " · доступ закрыт"}
                        </small>
                      </div>
                      {!a.is_admin ? (
                        <button
                          disabled={busy}
                          onClick={() => {
                            if (
                              a.active &&
                              !window.confirm(
                                "Закрыть доступ и завершить все сеансы сотрудника " +
                                  a.login +
                                  "?",
                              )
                            )
                              return;
                            run("status", { account: a.id, active: !a.active });
                          }}
                        >
                          {a.active ? "Закрыть доступ" : "Вернуть доступ"}
                        </button>
                      ) : (
                        <span>Администратор</span>
                      )}
                    </div>
                  ))}
                </details>
              </>
            )}
          </>
        )}
      </div>
    </Panel>
  );
}
