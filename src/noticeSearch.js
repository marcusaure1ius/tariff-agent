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
