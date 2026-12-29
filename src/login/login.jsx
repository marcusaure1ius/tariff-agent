import React, { useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import TestBuild from "../TestBuild";
import { Input } from "@alfalab/core-components-input";
import { Button } from "@alfalab/core-components-button";
import { Eye, EyeOff, Radar, Snowflake, X } from "lucide-react";
import "@alfalab/core-components-vars/colors-bluetint.css";
import "@alfalab/core-components-vars/colors-addons.css";
import "@alfalab/core-components-vars/shadows-bluetint.css";
import "@alfalab/core-components-vars/border-radius.css";
import "@alfalab/core-components-vars/gaps.css";
import "@alfalab/core-components-vars/common.css";
import "@alfalab/core-components-vars/typography-vars.css";
import "./login.css";

const invitation = location.hash.startsWith("#join=")
  ? location.hash.slice(6)
  : null;
if (invitation !== null) history.replaceState(null, "", location.pathname);
const joining = invitation !== null;

const flakes = Array.from({ length: 95 }, (_, i) => {
  const size = 5 + ((i * 13) % 10);
  return (
    <i
      key={i}
      style={{
        left: ((i * 71.13) % 100) + "%",
        top: ((i * i * 0.213 + i * 41.37) % 110) - 5 + "%",
        opacity: 0.22 + (i % 7) * 0.07,
        animationDelay: -(i % 19) + "s",
        animationDuration: 14 + (i % 13) + "s",
      }}
    >
      {i % 4 === 1 ? (
        <Snowflake size={size} strokeWidth={1.6} />
      ) : (
        <span
          style={{
            width: size / 2,
            height: size / 2,
            filter: "blur(" + ((i % 3) + 0.5) + "px)",
          }}
        />
      )}
    </i>
  );
});

function Login() {
  const [snow, setSnow] = useState(() => {
    try {
      return localStorage.getItem("radarSnow") !== "off";
    } catch {
      return true;
    }
  });
  const [visible, reveal] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const help = useRef(null);

  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    setPending(true);
    setError("");
    try {
      const result = await fetch(joining ? "/api/activate" : "/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Tariff": "local" },
        body: JSON.stringify({
          ...(joining ? { name: fields.get("name"), token: invitation } : {}),
          username: fields.get("username").trim(),
          password: fields.get("password"),
        }),
      });
      if (result.ok) {
        if ("BroadcastChannel" in window) {
          const events = new BroadcastChannel("radar.session");
          events.postMessage("changed");
          events.close();
        }
        if (location.pathname === "/") location.reload();
        else location.replace("/" + location.hash);
        return;
      }
      if (result.status >= 400 && result.status < 500) {
        setError((await result.json()).detail);
        form.elements.password.select();
      } else throw Error();
    } catch {
      setError("Не удалось войти. Проверьте соединение и попробуйте ещё раз.");
    }
    setPending(false);
  }
  return (
    <div className="entryPage">
      {snow && (
        <div className="flakes" aria-hidden="true">
          {flakes}
        </div>
      )}
      <div className="entryTools">
        <span className="radarMark" aria-hidden="true">
          <Radar size={28} strokeWidth={2} />
        </span>
        <button
          className="winter"
          type="button"
          aria-label="Снег"
          aria-pressed={snow}
          title={snow ? "Выключить снег" : "Включить снег"}
          onClick={() => {
            setSnow(!snow);
            try {
              localStorage.setItem("radarSnow", snow ? "off" : "on");
            } catch {
              /* Optional preference */
            }
          }}
        >
          <Snowflake size={19} />
          <EyeOff size={18} />
        </button>
        <button
          className="helpLink"
          type="button"
          onClick={() => help.current.showModal()}
        >
          Помощь
        </button>
      </div>
      <main>
        <TestBuild />
        <h1>Тарифный радар</h1>
        <p>
          {joining
            ? "Создайте учётную запись по приглашению"
            : "Вход в рабочее пространство"}
        </p>
        <form
          method="post"
          action={joining ? "/api/activate" : "/api/login"}
          onSubmit={submit}
          onInput={() => setError("")}
        >
          {joining && (
            <Input
              size={56}
              block
              label="Имя и фамилия"
              name="name"
              autoComplete="name"
              required
              minLength={2}
              maxLength={64}
            />
          )}
          <Input
            size={56}
            block
            label="Логин"
            name="username"
            autoComplete="username"
            required
            maxLength={joining ? 48 : 64}
            hint={
              joining ? "Латинские буквы и цифры, от 3 символов" : undefined
            }
            autoCapitalize="off"
            spellCheck={false}
          />
          <Input
            size={56}
            block
            label="Пароль"
            name="password"
            minLength={joining ? 15 : 1}
            maxLength={256}
            hint={
              joining ? "От 15 символов. Подойдёт длинная фраза." : undefined
            }
            autoComplete={joining ? "new-password" : "current-password"}
            required
            type={visible ? "text" : "password"}
            rightAddons={
              <button
                className="reveal"
                type="button"
                onClick={() => reveal(!visible)}
                aria-label={visible ? "Скрыть пароль" : "Показать пароль"}
              >
                {visible ? <Eye size={21} /> : <EyeOff size={21} />}
              </button>
            }
          />
          {error && <div role="alert">{error}</div>}
          <Button
            size={56}
            block
            type="submit"
            view="primary"
            loading={pending}
          >
            {joining ? "Создать учётную запись" : "Войти"}
          </Button>
        </form>
        <button
          className="helpLink"
          type="button"
          onClick={() => help.current.showModal()}
        >
          Забыли логин или пароль?
        </button>
      </main>
      <dialog ref={help} aria-labelledby="helpTitle">
        <button
          type="button"
          className="close"
          aria-label="Закрыть"
          onClick={() => help.current.close()}
        >
          <X size={23} />
        </button>
        <h2 id="helpTitle">Как войти в радар</h2>
        <p>
          Используйте логин и пароль от Тарифного радара. Данные интернет-банка
          здесь не подходят.
        </p>
        <p>
          Если вы забыли пароль или ещё не получили доступ, обратитесь к
          администратору радара.
        </p>
        <Button
          block
          size={48}
          view="primary"
          onClick={() => help.current.close()}
        >
          Понятно
        </Button>
      </dialog>
    </div>
  );
}
createRoot(document.getElementById("entry")).render(<Login />);
