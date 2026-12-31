import React from "react";
import { date } from "./ui";
import "./extractionResult.css";

const reasons = {
  empty: "При старте не было заданий.",
  off: "Для этого запуска лимит заданий равен нулю.",
  disabled: "Для разбора моделью не настроен ключ.",
  budget: "Разбор остановлен по лимиту расходов.",
  day: "Закончились бюджетные сутки.",
  batch: "Обработчик дошёл до лимита заданий за один запуск.",
  errors: "Остались задания с повторными ошибками.",
  scope: "По выбранным портретам больше нет доступных заданий.",
  incomplete: "Часть условий требует дополнительной проверки.",
  finished: "В очереди больше нет заданий.",
  pending: "Часть очереди ожидает обработки.",
};
const fmt = (n) => Number(n).toLocaleString("ru-RU");
export default function ExtractionResult({ summary, latest = false }) {
  if (!summary || !Object.hasOwn(reasons, summary.reason)) return null;
  const q = summary;
  return (
    <div className="extractionResult">
      <small>
        <b>{latest ? "Последний разбор документов" : "Разбор документов"}</b>
        {q.at ? " · " + date(q.at, true) + " МСК" : ""} · {reasons[q.reason]}
      </small>
      <small>
        В очереди до разбора · {fmt(q.before)}. После · {fmt(q.after)}
        {q.held ? " (отложено " + fmt(q.held) + ")" : ""}.
      </small>
      {q.handled > 0 && (
        <>
          <small>
            Попыток с учётом повторов · {fmt(q.handled)}. Завершено полностью ·{" "}
            {fmt(q.completed)}.
          </small>
          <small>
            Новых строк с условиями · {fmt(q.added)}. Из них подтверждено
            автоматически · {fmt(q.approved)}.
          </small>
          {[
            ["divided", "Разделено на части"],
            ["retries", "Отправлено на повтор"],
            ["deferred", "Отложено после ошибок"],
            ["incomplete", "Разобрано не полностью"],
            ["obsolete", "Пропущено из прежних редакций"],
          ]
            .filter(([k]) => q[k] > 0)
            .map(([k, label]) => (
              <small key={k}>
                {label} · {fmt(q[k])}
              </small>
            ))}
        </>
      )}
    </div>
  );
}
