import React, { useEffect, useState } from "react";
import { api, dayLabel } from "./ui";
import { baseTerms } from "./PortfolioFields";
import { rub, diff } from "./CostHistory";

// Retain only calculation inputs in this open tab. No account data or prices go in the link.
let selected = null;
export function rememberCalculation(directory, query) {
  if (!directory.group || !query) {
    selected = null;
    return;
  }
  const { profile, mode, terms, fixed, start, end, on } = query;
  selected = {
    team: directory.team,
    id: directory.group.id,
    query: { profile, mode, terms, fixed, start, end, on },
  };
}
export function lastCalculation() {
  const params = new URLSearchParams(location.hash.split("?")[1]);
  return selected?.id === params.get("cohort") &&
    selected?.team === (params.get("space") || "")
    ? selected.query
    : null;
}

export function matrixRequest(group, filters, original) {
  if (!group || !filters.region || !filters.as_of) return null;
  const profile = original?.profile || "ip0";
  const day = filters.as_of;
  const same =
    !filters.segment ||
    (profile.startsWith("org") ? "ЮЛ" : "ИП") === filters.segment;
  const valid = original && original.start <= day && original.end >= day;
  return {
    mode: original?.mode || "best",
    banks: group.banks,
    group: group.name,
    start: valid ? original.start : day,
    end: valid ? original.end : day,
    on: day,
    profile: same ? profile : filters.segment === "ЮЛ" ? "org0" : "ip0",
    terms: { ...(original?.terms || baseTerms), region: filters.region },
    fixed: same
      ? Object.fromEntries(
          Object.entries(original?.fixed || {}).filter(([bank]) =>
            group.banks.includes(bank),
          ),
        )
      : {},
  };
}

export function MatrixCosts({ query }) {
  const [result, show] = useState(null);
  const request = query && JSON.stringify(query);
  useEffect(() => {
    if (!request) return;
    const abort = new AbortController();
    api("indices", JSON.parse(request), abort.signal)
      .then((data) => {
        if (!abort.signal.aborted) show({ request, data });
      })
      .catch((e) => {
        if (!abort.signal.aborted) show({ request, error: e.message });
      });
    return () => abort.abort();
  }, [request]);
  if (!request)
    return (
      <p className="hint">Для расчёта месячной стоимости выберите регион.</p>
    );
  if (result?.request !== request)
    return <small role="status">Сверяю расходы по группе…</small>;
  if (result.error)
    return (
      <small role="alert" className="ixError">
        {result.error}
      </small>
    );
  const { selected: p, inputs, preview } = result.data;
  return (
    <div className="ixMatrixSummary">
      <div>
        <b>
          Месяц РКО · {inputs.segment} · {rub(inputs.income)} поступлений ·{" "}
          {inputs.payments} плат.
        </b>{" "}
        · {dayLabel(p.day)} ·{" "}
        {query.mode === "fixed" ? "фиксированный пакет" : "лучший пакет"}
        {preview === p.day ? " · до сохранения наблюдения" : ""}
      </div>
      <div className="ixInputs">
        <span>
          Альфа <b>{rub(p.values.alfa?.total)}</b>
        </span>
        <span>
          Медиана <b>{rub(p.benchmarks.median.value)}</b>
        </span>
        <span>
          Среднее <b>{rub(p.benchmarks.mean.value)}</b>
        </span>
        <span>
          Минимум <b>{rub(p.benchmarks.best.value)}</b>
        </span>
        <span>
          Альфа к лидеру <b>{diff(p.benchmarks.best.delta)}</b>
        </span>
        <span>
          Место Альфы{" "}
          <b>
            {p.count && p.ranks.alfa
              ? p.ranks.alfa + " из " + Object.keys(p.values).length
              : "—"}
          </b>
        </span>
      </div>
      <small>
        Расходы по портрету включают полный набор операций. Доступны цены{" "}
        {Object.keys(p.values).length} из {result.data.members.length} банков. В
        таблице ниже показаны отдельные ставки по услугам.
      </small>
    </div>
  );
}
