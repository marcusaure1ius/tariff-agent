import React, { useEffect, useState, useId } from "react";
import { api } from "./ui";
import { titleFor } from "./portraitModel";
import { ChevronDown } from "lucide-react";

export const baseTerms = {
  region: "Москва",
  customer: "existing",
  zeroEligible: false,
  opened: null,
  transferStart: null,
  balance: 0,
  pos: 0,
  pro: "off",
  firstPro: false,
  proStart: null,
};
export const initialPortfolio = () => ({
  profile: "ip0",
  mode: "best",
  terms: { ...baseTerms },
  fixed: {},
  days: 1,
});
export function useCatalogue(enabled = true) {
  const [catalogue, set] = useState(null);
  const [retry, again] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const request = new AbortController();
    api("indices", null, request.signal)
      .then((x) => {
        if (!request.signal.aborted) set(x);
      })
      .catch((e) => {
        if (!request.signal.aborted) set({ error: e.message });
      });
    return () => request.abort();
  }, [enabled, retry]);
  return {
    catalogue,
    reload: () => {
      again((x) => x + 1);
    },
  };
}
export function ProfileSelect({ catalogue, profile, change }) {
  return (
    <label className="ixField ixGrow">
      Портрет клиента
      <select
        value={profile}
        aria-label="Портрет клиента"
        onChange={(e) => change(e.target.value)}
      >
        {catalogue.presets.map((r) => (
          <option value={r.id} key={r.id}>
            {titleFor(r)}
          </option>
        ))}
      </select>
    </label>
  );
}

export function RegionField({ catalogue, terms, change }) {
  const id = useId();
  return (
    <label className="ixField">
      Регион
      <input
        aria-label="Регион сравнения"
        list={id}
        minLength={2}
        maxLength={80}
        required
        value={terms.region}
        onChange={(e) => change({ region: e.target.value })}
      />
      <datalist id={id}>
        {catalogue.regions.map((s) => (
          <option key={s}>{s}</option>
        ))}
      </datalist>
    </label>
  );
}

export function Customer({ terms, change }) {
  return (
    <label className="ixField">
      Клиент
      <select
        aria-label="Клиент"
        value={terms.customer}
        onChange={(e) =>
          change({
            customer: e.target.value,
            ...(e.target.value === "existing"
              ? {
                  zeroEligible: false,
                  ...(terms.pro === "automatic" ? { pro: "off" } : {}),
                }
              : {}),
          })
        }
      >
        <option value="new">При открытии счёта</option>
        <option value="existing">Действующий</option>
      </select>
    </label>
  );
}

export function BundleFields({ terms: t, change }) {
  function when(k, title, required = false) {
    return (
      <label className="ixField">
        {title}
        <input
          required={required}
          type="date"
          value={t[k] || ""}
          min={k === "opened" ? "" : t.opened || ""}
          onChange={(e) => change({ [k]: e.target.value || null })}
        />
      </label>
    );
  }
  function amount(k, title) {
    return (
      <label className="ixField">
        {title}
        <input
          type="number"
          min={0}
          max={1e12}
          step={1}
          value={t[k] ?? ""}
          onChange={(e) =>
            change({ [k]: e.target.value === "" ? 0 : Number(e.target.value) })
          }
        />
      </label>
    );
  }
  return (
    <details className="ixTerms">
      <summary>
        <ChevronDown size={16} /> Пакет переводов, подписка и льготы
      </summary>
      <div className="ixRow">
        {when(
          "opened",
          "Дата открытия счёта",
          !!t.transferStart || t.pro === "automatic",
        )}
        {when("transferStart", "Подключение пакета переводов")}
        {amount("balance", "Остаток за прошлый месяц, ₽")}
        {amount("pos", "Покупки по картам POS/E-POS, ₽")}
      </div>
      {t.customer === "new" && (
        <label className="ixOption">
          <input
            type="checkbox"
            checked={t.zeroEligible}
            onChange={(e) => change({ zeroEligible: e.target.checked })}
          />
          Для «Ноль за обслуживание» подтверждаю выручку до 350 млн ₽ в год,
          один рублёвый счёт и Альфа-Бизнес Онлайн
        </label>
      )}
      <div className="ixRow">
        <label className="ixField">
          Подписка «Альфа-Про»
          <select
            value={t.pro}
            onChange={(e) =>
              change({ pro: e.target.value, proStart: null, firstPro: false })
            }
          >
            <option value="off">Без подписки</option>
            <option value="on">Подключена</option>
            {t.customer === "new" && (
              <option value="automatic">По правилам открытия</option>
            )}
          </select>
        </label>
        {t.pro === "on" && (
          <>
            {when("proStart", "Подключение Альфа-Про", t.firstPro)}
            <label className="ixOption">
              <input
                type="checkbox"
                checked={t.firstPro}
                onChange={(e) => change({ firstPro: e.target.checked })}
              />
              Первое подключение
            </label>
          </>
        )}
      </div>
      <small>
        Даты нужны для проверки стартовых льгот. Месяц подключения считается
        первым. Для льготы по покупкам используем остаток и покупки за прошлый
        месяц. При сравнении за период повторяем заданный сценарий на каждую
        дату.
      </small>
    </details>
  );
}

export function ModeSwitch({ value, change }) {
  return (
    <div role="group" className="ixMode" aria-label="Выбор тарифа">
      {[
        ["best", "Лучший пакет"],
        ["fixed", "Фиксированный пакет"],
      ].map(([k, label]) => (
        <button
          key={k}
          type="button"
          aria-pressed={value === k}
          onClick={() => change(k)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export function PortfolioInput({ portfolio: p, set, allowDate = false }) {
  const { catalogue: c, reload } = useCatalogue(!!p);
  const change = (patch) => set({ ...p, ...patch });
  const terms = (patch) => change({ terms: { ...p.terms, ...patch } });
  return (
    <div className="ixPortfolio">
      <label className="ixOption">
        <input
          type="checkbox"
          checked={!!p}
          onChange={(e) => set(e.target.checked ? initialPortfolio() : null)}
        />
        Рассчитать стоимость РКО по портрету
      </label>
      {p &&
        (c?.error ? (
          <p role="alert" className="ixError">
            {c.error}{" "}
            <button type="button" className="link" onClick={reload}>
              Повторить
            </button>
          </p>
        ) : !c ? (
          <small>Загружаю портреты…</small>
        ) : (
          <>
            <div className="ixRow">
              <ProfileSelect
                catalogue={c}
                profile={p.profile}
                change={(profile) => change({ profile })}
              />
              <RegionField catalogue={c} terms={p.terms} change={terms} />
              <Customer terms={p.terms} change={terms} />
              <label className="ixField">
                Дней в периоде
                <input
                  type="number"
                  value={p.days}
                  min="1"
                  max="366"
                  required
                  onChange={(e) =>
                    change({
                      days: e.target.value ? Number(e.target.value) : "",
                    })
                  }
                />
              </label>
              {allowDate && (
                <label className="ixField">
                  По дату включительно
                  <input
                    type="date"
                    value={p.through || ""}
                    onChange={(e) =>
                      change({ through: e.target.value || null })
                    }
                  />
                </label>
              )}
            </div>
            <ModeSwitch value={p.mode} change={(mode) => change({ mode })} />
            <BundleFields terms={p.terms} change={terms} />
            <small>
              {p.mode === "fixed"
                ? "Для каждого банка закрепим самое дешёвое допустимое сочетание на начало периода."
                : "На каждый день найдём наиболее выгодное сочетание для этого портрета."}{" "}
              {(!allowDate || !p.through) &&
                "Период заканчивается в день запуска по Москве."}
            </small>
          </>
        ))}
    </div>
  );
}
