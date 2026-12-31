// Match signs, dates and numbers in the displayed wording of public updates.
export function normalizeSearch(value) {
  return value
    .toLocaleLowerCase("ru-RU")
    .replaceAll("ё", "е")
    .replace(/[‑–]/g, "-")
    .replace(/(\d)[ \u00a0\u202f]+(?=\d{3}(?:\D|$))/g, "$1")
    .replace(/(\d)\.(?=\d)/g, "$1,")
    .trim();
}

export function termLabel(row) {
  const plural = new Intl.PluralRules("ru").select(row.end);
  const term =
    (row.start === row.end ? row.start : row.start + "–" + row.end) +
    " " +
    ({ one: "день", few: "дня" }[plural] || "дней");
  return row.amountRange ? term + " · " + row.amountRange : term;
}

// Match by amount only on grids with a known column. Both neighbours
// count at a shared endpoint, as on the deposit desk.
function amountsIn(text) {
  const amounts = [];
  const rest = text.replace(
    /(?:^|\s)(?:на )?(\d{1,14})(,\d{1,2})?\s*(?:(млн|миллион(?:а|ов)?|тыс\.?|тысяч(?:а|и)?|млрд|миллиард(?:а|ов)?)\s*(?:₽|руб(?:\.|лей|ля|ль)?|rub)?|₽|руб(?:\.|лей|ля|ль)?|rub)(?=\s|$)/gu,
    (_, whole, tail, unit = "") => {
      const factor =
        unit.startsWith("млрд") || unit.startsWith("миллиард")
          ? 1e9
          : unit.startsWith("млн") || unit.startsWith("миллион")
            ? 1e6
            : unit
              ? 1e3
              : 1;
      const cents =
        Number(whole) * 100 + Number((tail || "").slice(1).padEnd(2, "0"));
      amounts.push(cents * factor);
      return " ";
    },
  );
  return { amounts, rest };
}

// One result opens the entire revision. Match all tokens against the
// same product and term, even if another change is the default headline.
export function filterSite(row, bank, text) {
  const q = normalizeSearch(text);
  if (!q) return row;
  const context = normalizeSearch([bank, row.scope].filter(Boolean).join(" "));
  if (!row.termChanges?.length) {
    const value = context + " " + normalizeSearch(row.title + " " + row.body);
    return q.split(/\s+/).every((x) => value.includes(x)) ? row : null;
  }
  const days = [];
  const grid = row.termChanges.some((r) => r.amountRange);
  const raw = q
    .replace(/[«»"]/g, "")
    .replace(/(^|\s)(?:на сутки|одни сутки|один день)(?=\s|$)/gu, " 1 день")
    .replace(
      /(?:^|\s)(?:на )?(\d{1,3})\s*(?:дня|дней|день|дн\.?|суток|сутки)(?=\s|$)/gu,
      (_, n) => {
        days.push(Number(n));
        return " ";
      },
    );
  const { amounts, rest } = grid ? amountsIn(raw) : { amounts: [], rest: raw };
  if (amounts.length > 1 || (grid && days.length > 1)) return null;
  if (
    amounts.length &&
    (!Number.isSafeInteger(amounts[0]) ||
      /(?:^|\s)(?:от|до|около|примерно|более|менее|между)(?=\s|$)/u.test(rest))
  )
    return null;
  const terms = rest.split(/\s+/).filter(Boolean);
  const matches = row.termChanges.filter((r) => {
    if (!days.every((n) => n >= r.start && n <= r.end)) return false;
    if (
      !amounts.every(
        (n) =>
          r.minimum * 100 <= n && (r.maximum === null || n <= r.maximum * 100),
      )
    )
      return false;
    const value =
      context +
      " " +
      normalizeSearch(
        ["Депозит", r.plan, termLabel(r), r.before, r.after, "годовых"].join(
          " ",
        ),
      );
    return terms.every((t) =>
      /^(?:универсальный|универсальный\+)$/.test(t)
        ? normalizeSearch(r.plan) === t
        : value.includes(t),
    );
  });
  if (!matches.length) return null;
  if (matches.length === row.termChanges.length && !amounts.length) return row;
  const selected = matches[0];
  return {
    ...row,
    selectedTerms: matches.map((r) => r.plan + " · " + termLabel(r)),
    title: "Депозит «" + selected.plan + "» · " + termLabel(selected),
    body:
      selected.before +
      " → " +
      selected.after +
      " годовых" +
      (matches.length > 1 ? " · Совпадений " + matches.length : ""),
  };
}
