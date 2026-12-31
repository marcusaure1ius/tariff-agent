import React from "react";
import { Btn, Panel } from "./ui";

// Do not download editors, settings and detailed analyses on the daily overview.
// Keep navigation and any underlying work available if a tab outlives a deploy.
function ModuleFailure({ panel = false }) {
  const message = (
    <div role="alert" className="empty">
      Не удалось загрузить раздел. Проверьте соединение. Перед обновлением
      страницы сохраните незавершённую работу.{" "}
      <Btn onClick={() => window.location.reload()}>Обновить страницу</Btn>
    </div>
  );
  return panel ? <Panel title="Раздел недоступен">{message}</Panel> : message;
}
export function deferred(load, name = "default", isPanel = false) {
  return React.lazy(() =>
    load().then(
      (module) => ({ default: module[name] }),
      () => ({ default: () => <ModuleFailure panel={isPanel} /> }),
    ),
  );
}
