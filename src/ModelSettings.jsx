import React, { useState } from "react";
import { api, Btn } from "./ui";

const notices = {
  save: "Настройки сохранены. Проверьте подключение перед включением.",
  check: "Инструмент вызван. Структурированный ответ и код совпали.",
  activate: "Модель подключена к агенту.",
  disable: "Модель выключена. Доступен локальный поиск.",
  delete: "Ключ и настройки удалены.",
};

export default function ModelSettings() {
  const [saved, setSaved] = useState(null);
  const [busy, working] = useState("");
  const [message, notice] = useState("");
  const [error, fail] = useState("");
  const [dirty, changed] = useState(false);
  async function send(action, values = {}) {
    if (busy) return;
    working(action);
    notice("");
    fail("");
    try {
      const state = await api(
        "access/model",
        action === "view"
          ? undefined
          : { revision: saved.revision, action, ...values },
      );
      setSaved(state);
      changed(false);
      if (state.test && !state.test.ok) fail(state.test.reason);
      else notice(notices[action] || "");
    } catch (e) {
      fail(e.message);
    } finally {
      working("");
    }
  }
  function save(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    form.elements.namedItem("key").value = "";
    if (!values.key) delete values.key;
    send("save", { ...values, daily: Number(values.daily) });
  }
  const disabled = dirty || !!busy || !saved?.available;
  return (
    <details
      className="acBlock acModel"
      onToggle={(e) => {
        if (e.currentTarget.open && !saved && !busy) send("view");
      }}
    >
      <summary>Модель агента{saved?.enabled ? " · подключена" : ""}</summary>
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
      {saved ? (
        <form
          key={saved.revision}
          onSubmit={save}
          onChange={() => changed(true)}
          autoComplete="off"
        >
          <p>
            {saved.enabled
              ? "Внешняя модель включена."
              : saved.configured
                ? "Подключение выключено."
                : "Работает локальный поиск."}{" "}
            За сегодня учтено {saved.spent.toLocaleString("ru-RU")} токенов
            {saved.daily ? " из " + saved.daily.toLocaleString("ru-RU") : ""}.
            Сброс лимита в полночь по Москве.
          </p>
          {!saved.available && (
            <div role="alert" className="acError">
              Хранилище ключей не настроено. Сохранение и проверка недоступны.
            </div>
          )}
          <label>
            Адрес API
            <input
              type="url"
              required
              name="endpoint"
              defaultValue={saved.endpoint}
              placeholder="https://api.example.com/v1"
              maxLength={500}
              disabled={!!busy}
            />
            <small>
              Используем Chat Completions. Указывайте одобренного поставщика и
              адрес без ключа.
            </small>
          </label>
          <label>
            Название модели
            <input
              required
              maxLength={190}
              defaultValue={saved.model}
              name="model"
              placeholder="Идентификатор у поставщика"
              disabled={!!busy}
            />
          </label>
          <label>
            Ключ API
            <input
              type="password"
              autoComplete="new-password"
              required={!saved.configured}
              name="key"
              maxLength={4096}
              placeholder={
                saved.configured
                  ? "Сохранён · введите для замены"
                  : "Ключ поставщика"
              }
              disabled={!!busy}
            />
            <small>
              При смене адреса введите ключ заново. После сохранения модель
              выключится до проверки.
            </small>
          </label>
          <label>
            Лимит токенов в день
            <input
              required
              type="number"
              inputMode="numeric"
              name="daily"
              min={1}
              max={50000000}
              defaultValue={saved.daily || ""}
              disabled={!!busy}
            />
          </label>
          <div className="acRow">
            <Btn type="submit" disabled={!saved.available || !!busy || !dirty}>
              Сохранить
            </Btn>
            {saved.configured && (
              <Btn
                type="button"
                onClick={() => send("check")}
                disabled={disabled}
              >
                {busy === "check" ? "Проверяем…" : "Проверить подключение"}
              </Btn>
            )}
          </div>
          {saved.configured && (
            <>
              <small>
                Проверка отправляет два запроса со случайным кодом. Поставщик
                может взимать плату. После включения модели ей станут доступны
                текст поручения и выбранные фрагменты открытых материалов.
              </small>
              <div className="acRow">
                {saved.enabled ? (
                  <Btn
                    type="button"
                    disabled={!!busy}
                    onClick={() => send("disable")}
                  >
                    Выключить модель
                  </Btn>
                ) : (
                  <Btn
                    type="button"
                    disabled={!saved.verified || disabled}
                    onClick={() => send("activate")}
                  >
                    Включить модель
                  </Btn>
                )}
                <Btn
                  type="button"
                  disabled={!!busy}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Отключить поставщика и удалить ключ и настройки модели?",
                      )
                    )
                      send("delete");
                  }}
                >
                  Удалить ключ
                </Btn>
              </div>
            </>
          )}
        </form>
      ) : busy ? (
        <p>Загружаем настройки…</p>
      ) : (
        <Btn type="button" onClick={() => send("view")}>
          Повторить
        </Btn>
      )}
    </details>
  );
}
