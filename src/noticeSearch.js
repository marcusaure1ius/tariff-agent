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
  if (row.start === row.end) return row.start + " день";
  const plural = new Intl.PluralRules("ru").select(row.end);
  return (
    row.start +
    "–" +
    row.end +
    " " +
    ({ one: "день", few: "дня" }[plural] || "дней")
  );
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
  const rest = q
    .replace(/[«»"]/g, "")
    .replace(
      /(?:^|\s)(?:на )?(\d{1,3})\s+(?:дня|дней|день|дн\.?)(?=\s|$)/gu,
      (_, n) => {
        days.push(Number(n));
        return " ";
      },
    );
  const terms = rest.split(/\s+/).filter(Boolean);
  const matches = row.termChanges.filter((r) => {
    if (!days.every((n) => n >= r.start && n <= r.end)) return false;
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
  if (matches.length === row.termChanges.length) return row;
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
