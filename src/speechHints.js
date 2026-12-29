// Only suggest changes to ambiguous words in the newly dictated fragment.
// Never change a number, edit typed text or apply a suggestion automatically.
const rules = [
  [
    /сравнив|проверь|сравни|покажи|ставк/iu,
    /(?<!\p{L})(?:сравнивая\s+в[её]рн[еэ]йт?)(?!\p{L})/iu,
    "сравнивай овернайт",
  ],
  [
    /сравни|ставк|услови/iu,
    /(?<!\p{L})[оа]верной\s+ту[ао]?(?!\p{L})/iu,
    "овернайт у",
  ],
  [
    /выпад[еу]т|выйд[еу]т|перестан[еу]т входить/iu,
    /(?<!\p{L})из\s+стро[йи]?ки(?!\p{L})/iu,
    "из тройки",
  ],
  [/тариф|комисси|перевод/iu, /(?<!\p{L})парколу(?!\p{L})/iu, "по РКО у"],
  [/банк|тариф|ставк|сч[её]т/iu, /(?<!\p{L})избера(?!\p{L})/iu, "и Сбера"],
];

export function speechHints(fragment) {
  return rules.flatMap(([context, pattern, replacement]) => {
    if (!context.test(fragment)) return [];
    const found = pattern.exec(fragment);
    if (!found) return [];
    const start = found.index;
    const after = start + found[0].length;
    const next = fragment.slice(0, start) + replacement + fragment.slice(after);
    return [{ from: found[0], to: replacement, next }];
  });
}
