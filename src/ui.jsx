import { restoreEvidence } from "./rateAreas";
import React, { useContext, createContext, useEffect, useRef } from "react";
import { Button } from "@alfalab/core-components-button";
import { AlfaBankLogoMIcon } from "@alfalab/icons-logotype/AlfaBankLogoMIcon";
import { Select as AlfaSelect } from "@alfalab/core-components-select";
import { X, ArrowUpRight } from "lucide-react";
export const Context = createContext(null);
export const useApp = () => useContext(Context);
export const Alfa = AlfaBankLogoMIcon;
export const money = (n, k, unit) =>
  n == null
    ? "По условиям"
    : Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 4 }) +
      " " +
      (unit || (["cash", "withdraw"].includes(k) ? "%" : "₽"));
const calendar = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Europe/Moscow",
});
export const dayLabel = (v) => calendar.format(new Date(v)).replace(" г.", "");
export const date = (v, long = false) =>
  new Date(v)
    .toLocaleString("ru-RU", {
      day: "numeric",
      month: "short",
      timeZone: "Europe/Moscow",
      ...(long ? { year: "numeric", hour: "2-digit", minute: "2-digit" } : {}),
    })
    .replace(" г.", "");
let accountId = null;
let choices = {};
let writes = Promise.resolve();

export function bindAccount(data) {
  if (accountId && accountId !== data.account?.id) {
    window.location.reload();
    return;
  }
  if (!accountId && data.account) {
    accountId = data.account.id;
    choices = { ...data.personalSettings };
  }
}

export const settingsStore = {
  getItem(key) {
    return accountId
      ? (choices[key] ?? null)
      : window.localStorage.getItem(key);
  },
  setItem(key, value) {
    if (!accountId) return window.localStorage.setItem(key, value);
    choices[key] = value;
    writes = writes
      .then(() => api("access/preferences", { key, value }))
      .catch((error) => {
        window.dispatchEvent(
          new CustomEvent("radar:preference-error", { detail: error.message }),
        );
      });
  },
};

export async function api(path, body, signal) {
  const binding = accountId ? { "X-Radar-Account": accountId } : {};
  const compact =
    path === "state?view=desk" || (path === "compare" && body?.detail);
  if (compact)
    binding["X-Radar-Layout"] =
      path === "state?view=desk" ? "desk-v2" : "clauses-v1";
  const isForm = body instanceof FormData || body instanceof Blob;
  const resp = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          signal,
          headers: {
            ...binding,
            "X-Tariff": "local",
            ...(!isForm ? { "Content-Type": "application/json" } : {}),
          },
          body: isForm ? body : JSON.stringify(body),
        }
      : { headers: binding, signal },
  );
  if (resp.status === 401) {
    window.location.reload();
    throw Error("Сессия завершена");
  }
  let data;
  try {
    data = await resp.json();
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw Error(
      resp.status >= 500
        ? "Сервис временно недоступен. Повторите запрос через несколько секунд."
        : "Не удалось прочитать ответ. Обновите страницу.",
    );
  }
  if (!resp.ok)
    throw Error(
      typeof data?.detail === "string"
        ? data.detail
        : data?.detail
            ?.find?.(
              (entry) =>
                entry.type === "value_error" &&
                /^Value error, [А-ЯЁ]/u.test(entry.msg),
            )
            ?.msg.slice(13) || "Проверьте введённые данные",
    );
  return compact ? restoreEvidence(data) : data;
}
export function Btn({ children, icon: Icon, ...props }) {
  return (
    <Button
      size={40}
      leftAddons={Icon ? <Icon size={18} /> : undefined}
      {...props}
    >
      {children}
    </Button>
  );
}
const logos = new Map([
  ["alfa", "alfa.png"],
  ["sber", "sber.png"],
  ["tbank", "tbank.png"],
  ["tochka", "tochka.png"],
  ["vtb", "vtb.jpg"],
  ["psb", "psb.png"],
  ["ozon", "ozon.png"],
  ["wb", "wb.png"],
  ["modul", "modul.png"],
  ["raif", "raif.png"],
]);

export function Logo({ bank }) {
  const file = logos.get(bank);
  const { db } = useApp();
  return (
    <span
      aria-hidden="true"
      className={"logo " + (file ? bank : "genericBank")}
    >
      {file ? (
        <img src={"/banks/" + file} alt="" width="32" height="32" />
      ) : (
        db.banks[bank]?.[0]?.slice(0, 1)
      )}
    </span>
  );
}
const PanelRoot = createContext(null);

export function Select({
  value,
  defaultValue,
  name,
  onChange,
  options,
  label,
  multiple = false,
  placeholder = label,
  valueRenderer,
}) {
  const panel = useContext(PanelRoot);
  const [local, setLocal] = React.useState(defaultValue);
  // A non-empty key also represents "all" filters whose form value is "".
  const items = React.useMemo(
    () =>
      Object.entries(options).map(([id, content]) => ({
        key: "v:" + id,
        content: logos.has(id) ? (
          <span className="bankOption">
            <Logo bank={id} />
            <span className="bankName">{content}</span>
          </span>
        ) : (
          content
        ),
        value: { id, name: content },
      })),
    [options],
  );
  const selected =
    items.find((r) => r.value.id === String(value ?? local ?? "")) ?? items[0];
  // Browser dialogs are in the top layer. The menu must be inside that layer.
  const container = React.useCallback(
    () => panel?.current ?? document.body,
    [panel],
  );
  return (
    <>
      <AlfaSelect
        className="select"
        fieldClassName="radarField"
        optionsListClassName="radarOptions"
        optionClassName="radarOption"
        size={40}
        optionsSize={48}
        options={items}
        optionProps={{ "aria-label": label }}
        multiple={multiple}
        selected={multiple ? value.map((id) => "v:" + id) : selected?.key}
        placeholder={placeholder}
        valueRenderer={valueRenderer}
        breakpoint={720}
        preventFlip={false}
        visibleOptions={7}
        showSearch={items.length > 14}
        searchProps={{
          componentProps: {
            placeholder: "Поиск",
            "aria-label": "Поиск по списку",
          },
        }}
        popoverProps={{ getPortalContainer: container }}
        bottomSheetProps={{ container, title: label }}
        onChange={({ selected: item, selectedMultiple }) => {
          if (multiple) {
            onChange(selectedMultiple.map((option) => option.value.id));
            return;
          }
          if (!item) return;
          if (value === undefined) setLocal(item.value.id);
          onChange?.(item.value.id);
        }}
      />
      {name && (
        <input type="hidden" name={name} value={selected?.value.id ?? ""} />
      )}
    </>
  );
}
export function External({ href, children }) {
  const match =
    typeof children === "string" && children.match(/^(.*\s)(\S{1,35})$/u);
  const icon = <ArrowUpRight size={15} />;
  return (
    <a target="_blank" rel="noopener noreferrer" href={href}>
      {match ? (
        <>
          {match[1]}
          <span className="linkEnd">
            {match[2]} {icon}
          </span>
        </>
      ) : (
        <>
          {children} {icon}
        </>
      )}
    </a>
  );
}
export function Panel({ title, children, onDismiss }) {
  const { close: dismiss, notice } = useApp();
  const close = onDismiss || dismiss;
  const ref = useRef();
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="sheet">
        <div className="spread">
          <h2>{title}</h2>
          <button className="round" onClick={close} aria-label="Закрыть">
            <X size={20} />
          </button>
        </div>
        <PanelRoot.Provider value={ref}>{children}</PanelRoot.Provider>
        {notice && (
          <div className="alert" role="status">
            {notice}
          </div>
        )}
      </div>
    </dialog>
  );
}
export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}
export function ServiceSelect({ value, onChange }) {
  const { db } = useApp();
  return (
    <Select
      value={value}
      onChange={onChange}
      label="Услуга"
      options={Object.fromEntries(
        Object.entries(db.services).map(([k, v]) => [k, v[0]]),
      )}
    />
  );
}
