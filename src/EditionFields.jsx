import React from "react";

const amountPattern = /^(?:0|[1-9]\d{0,13})(?:[.,]\d{1,2})?$/;
const day = (iso) => iso.split("-").reverse().join(".");
export const amountOf = (raw) =>
  String(raw ?? "")
    .replace(/[\s\u00a0]/gu, "")
    .replace(",", ".");

export function editionLabel(edition) {
  const name = edition.bank === "psb" ? "ПСБ" : "Делобанк";
  const amount = amountOf(edition.amount);
  const [left, right] = amount.split(".");
  const rubles =
    left.replace(/\B(?=(?:\d{3})+(?!\d))/g, " ") +
    (right && right !== "00" ? "," + right.padEnd(2, "0") : "");
  return [
    name,
    "редакция с " + day(edition.effective),
    edition.package,
    amount ? rubles + " ₽" : "все остатки",
  ]
    .filter(Boolean)
    .join(" · ");
}

export const editionGoal = (edition) =>
  "Отслеживай переход на новую редакцию по накопительному счёту. " +
  editionLabel(edition) +
  ".";

export function editionError(edition, options) {
  if (!edition) return "";
  const info = options[edition.bank];
  if (!info || info.effective !== edition.effective)
    return "Для этой редакции нет актуальной пары сборников. Проверьте выбор банка.";
  if (edition.package && !info.packages.includes(edition.package))
    return "Выберите пакет из списка банка.";
  const amount = amountOf(edition.amount);
  if (!amount && !edition.amount) return "";
  if (!amountPattern.test(amount) || Number(amount) <= 0)
    return "Укажите положительный остаток в рублях с точностью до копейки или очистите поле.";
  if (info.bounds.includes(Number(amount)))
    return "Сумма на границе диапазонов. Уточните условие у банка или очистите поле для проверки всех диапазонов.";
  return "";
}

export default function EditionFields({
  options,
  edition,
  change,
  names,
  error,
}) {
  const info = options[edition.bank];
  return (
    <fieldset className="taskBlock">
      <legend>Редакции накопительного счёта</legend>
      <div className="taskFields">
        <label>
          Банк и дата перехода
          <select
            value={edition.bank}
            onChange={(e) => {
              const bank = e.target.value;
              change({
                bank,
                effective: options[bank].effective,
                package: null,
                amount: edition.amount,
              });
            }}
          >
            {Object.entries(options).map(([key, o]) => (
              <option key={key} value={key}>
                {names[key]} · с {day(o.effective)}
              </option>
            ))}
          </select>
        </label>
        {info?.packages.length > 0 && (
          <label>
            Пакет при открытии
            <select
              value={edition.package || ""}
              onChange={(e) =>
                change({ ...edition, package: e.target.value || null })
              }
            >
              <option value="">Все пакеты</option>
              {info.packages.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          Остаток в рублях
          <input
            type="text"
            inputMode="decimal"
            autoComplete="off"
            maxLength={28}
            value={edition.amount ?? ""}
            placeholder="Все диапазоны"
            aria-invalid={!!error}
            aria-describedby="editionHint"
            onChange={(e) =>
              change({ ...edition, amount: e.target.value || null })
            }
          />
        </label>
      </div>
      {error && (
        <p className="rsError" role="alert">
          {error}
        </p>
      )}
      <small id="editionHint">{info?.scope}</small>
      <p className="rsNote">
        Проверка двух официальных сборников. Если оставить сумму пустой, агент
        сверит все диапазоны. Уведомление по условию придёт при подтверждении
        перехода или изменении выбранных ставок. Для проверки используются
        параметры этой формы.
      </p>
    </fieldset>
  );
}
