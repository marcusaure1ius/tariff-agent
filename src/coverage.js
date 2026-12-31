// Each cell represents a bank and a product. One document may support
// several products, and several documents may support a single cell.
export const coverageFilters = {
  direct: "Есть прямой источник",
  missing: "Нет прямого источника",
  notice: "Справочные условия",
  eligible: "Есть данные для расчёта",
  issue: "Ошибки проверки",
  finished: "Проверка завершена",
  unfinished: "Проверка не завершена",
};

const metrics = ["direct", "finished", "notice", "eligible", "issue"];

export const blankCoverage = { bank: "", term: "", product: "", state: "" };

function matches(row, state) {
  switch (state) {
    case "direct":
      return row.sources.length > 0;
    case "missing":
      return row.sources.length === 0;
    case "notice":
      return !!row.notice;
    case "eligible":
      return row.comparable;
    case "issue":
      return row.status === "partial" || row.status === "failed";
    case "finished":
      return row.complete;
    case "unfinished":
      return !row.complete;
    default:
      return !state || row.status === state;
  }
}

const searchable = (s) =>
  s
    .toLowerCase()
    .replaceAll("ё", "е")
    .replace(/[^\p{L}\p{N}]/gu, "");

export function coverageView(items, { bank, term, product, state }) {
  const q = searchable(term);
  const scope = items.filter(
    (r) =>
      (!bank || bank === r.bank) &&
      (!product || product === r.product) &&
      (!term.trim() || (q && searchable(r.bankName).includes(q))),
  );
  const visible = scope.filter((r) => matches(r, state));
  const hit = new Set(visible);
  const rows = new Map();
  // Keep the bank's other products visible for context with a status filter.
  // The summary only counts matches.
  for (const r of visible) if (!rows.has(r.bank)) rows.set(r.bank, new Map());
  for (const r of scope) rows.get(r.bank)?.set(r.product, r);
  const totals = metrics.map((key) => ({
    key,
    name: coverageFilters[key],
    count: visible.filter((r) => matches(r, key)).length,
  }));
  return {
    hit,
    totals,
    rows: Array.from(rows.values()),
    count: visible.length,
    scope: scope.length,
    banks: new Set(items.map((r) => r.bank)).size,
  };
}
