import React, { useRef, useState } from "react";
import { api, Btn, useApp } from "./ui";

export function SiteCitation({ record, onOpen }) {
  if (!/^[a-f0-9]{32}$/.test(record.page)) return null;
  return (
    <button
      className="link siteCitation"
      type="button"
      onClick={() => onOpen(record.page)}
    >
      Сравнить редакции [{record.n}]
    </button>
  );
}

export function SiteDraft({ result, disabled, children }) {
  const { close, go } = useApp();
  const [saving, pending] = useState(false);
  const [error, fail] = useState("");
  const active = useRef(false);
  const panel = useRef(null);
  async function save() {
    if (disabled || active.current) return;
    active.current = true;
    pending(true);
    fail("");
    try {
      const row = await api("tasks", {
        action: "draft",
        task: result.watch,
        requestId: result.requestId,
      });
      if (
        row.status !== "draft" ||
        !/^[a-f0-9]{32}$/.test(row.id) ||
        row.team
      ) {
        fail("Откройте личные задания и проверьте статус черновика.");
        return;
      }
      // A changed search may have already replaced the preview.
      if (!panel.current) return;
      close();
      go("tasks?task=" + row.id);
    } catch (e) {
      fail(e.message);
    } finally {
      active.current = false;
      pending(false);
    }
  }
  return (
    <section ref={panel} className="siteDraft" aria-label="Новое наблюдение">
      <strong>{result.watch.title}</strong>
      {children}
      {result.minimumWatch && (
        <span>{result.watch.query || "С подпиской и без неё"}</span>
      )}
      {result.transferLookup && (
        <span>
          Переводы физлицам ·{" "}
          {result.watch.condition.fee.monthly_rub.toLocaleString("ru-RU")} ₽ в
          месяц
        </span>
      )}
      <small>
        {result.watch.newsFilter
          ? ""
          : result.transferLookup
            ? "Первый запуск запомнит ставку. Уведомление придёт, когда ставка в выбранном диапазоне пересечёт порог. "
            : result.minimumWatch
              ? "Радар сообщит об изменении минимума на сайте Сбера. Сумма из вопроса и ставка в условие задания не входят. "
              : result.editionComparison
                ? "Радар сверит обе редакции и сообщит о переходе или изменении выбранных ставок. "
                : "Черновик сохранит фильтры для будущих изменений. "}
        Проверки начнутся после подтверждения расписания.
      </small>
      <Btn
        type="button"
        view="outlined"
        loading={saving}
        disabled={disabled || saving}
        onClick={save}
      >
        Сохранить личный черновик
      </Btn>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
