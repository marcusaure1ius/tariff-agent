import React from "react";
import ExtractionResult from "./ExtractionResult";
import "./queueState.css";

const count = (v) => Number(v).toLocaleString("ru-RU");

export function extractionState(db, activity) {
  const b = db.budget,
    processor = activity?.processor || (!activity ? db.extractionWorker : null);
  const policy =
    processor?.state === "current" && !activity?.error
      ? processor.extraction
      : null;
  const budgetLimit = policy ? Math.min(policy.limit, b.limit) : b.limit;
  const balance = Math.max(0, budgetLimit - b.spent - b.reserved);
  let state = "",
    help = "";
  if (!policy) {
    state =
      processor?.state === "late"
        ? "Сигнал обработчика задерживается"
        : "Настройки обработчика пока неизвестны";
    help = "Проверить, может ли обработчик запускать разбор, пока нельзя.";
  } else if (!policy.provider) {
    state = "Разбор моделью выключен";
    help =
      "В обработчике нет ключа Polza.ai. Сбор источников и разбор по правилам работают отдельно.";
  } else if (!policy.limit) {
    state = "Расходы на разбор отключены";
    help = "Дневной лимит в обработчике равен нулю.";
  } else if (!b.enabled || b.limit !== policy.limit) {
    state = "Настройки приложения и обработчика различаются";
    help =
      "Администратору стоит сверить ключ и дневной лимит разбора в обоих сервисах.";
  } else if (!balance) {
    state = "Дневной лимит исчерпан";
    help =
      "В остатке учтены платные запросы и резерв. Новый день начинается в полночь по Москве.";
  } else if (!policy.scheduler || !db.monitoring?.enabled) {
    state = "Плановый разбор остановлен";
    help =
      "Расписание проверок источников выключено. Администратор может запустить разбор вручную.";
  } else if (!policy.scheduled) {
    state = "При плановых проверках модель пропускает разбор";
    help =
      "При обходе число заданий на разбор равно нулю. Администратор может обработать очередь вручную.";
  } else {
    state = "Разбор моделью включён";
    help =
      "При плановом обходе обработчик берёт до " +
      count(policy.scheduled) +
      " заданий в пределах дневного лимита.";
  }
  const blocked = !db.pending
    ? "В очереди нет задач."
    : db.running || activity?.running
      ? "Уже выполняется задание."
      : !b.enabled
        ? "Для ручного запуска в приложении нужен ключ Polza.ai."
        : policy && !policy.provider
          ? "Для разбора нужен ключ в обработчике."
          : !balance
            ? "Для запуска нужен остаток дневного лимита."
            : "";
  return { policy, state, help, balance, budgetLimit, blocked };
}

export default function QueueState({ db, activity, compact = false }) {
  const { policy, state, help } = extractionState(db, activity);
  const q = db.extractionQueue;
  return (
    <section className="queueState" aria-label="Состояние разбора документов">
      <h3>{state}</h3>
      <p>{help}</p>
      {q && (
        <dl>
          <div>
            <dt>Без попыток</dt>
            <dd>{count(q.first)}</dd>
          </div>
          <div>
            <dt>На повторе</dt>
            <dd>{count(q.retry)}</dd>
          </div>
          <div>
            <dt>Отложено</dt>
            <dd>{count(q.stalled)}</dd>
          </div>
        </dl>
      )}
      <p>
        В очереди программы · {count(db.pending)}. Вопросов эксперту ·{" "}
        {db.review?.total != null ? count(db.review.total) : "нет данных"}.
      </p>
      {q && !compact && (
        <>
          <p>
            Доступно для обычного запуска · {count(q.ready)}. Из них с текстом ·{" "}
            {count(q.text)}, с изображениями · {count(q.pictures)}. Заданий с
            признаками цены · {count(q.priority)}.
          </p>
          {q.stalled > 0 && (
            <p>
              После трёх ошибок задание откладывается. Ручной запуск всей
              очереди вернёт в работу и отложенные задания.
            </p>
          )}
          {policy?.provider && policy.limit > 0 && (
            <p>
              {policy.manual
                ? "После ручной проверки источников лимит заданий на разбор — " +
                  count(policy.manual) +
                  "."
                : "При ручной проверке источников автоматический разбор моделью отключён."}
            </p>
          )}
        </>
      )}
      {!compact && (
        <ExtractionResult
          summary={db.lastExtraction ?? db.job?.extractionSummary}
          latest
        />
      )}
    </section>
  );
}
