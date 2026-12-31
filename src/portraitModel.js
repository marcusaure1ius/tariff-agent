// A failed check can invalidate a dated price without changing the document.
export function pricingVersion(db) {
  return JSON.stringify([
    db.today,
    ...[...new Set(db.docs.filter((doc) => doc.active).map((doc) => doc.bank))]
      .sort()
      .map((bank) => {
        const check = db.checks?.[bank];
        return [bank, check?.freshness?.tariffs, check?.captureId, check?.date];
      }),
    ...db.docs
      .filter((doc) => doc.active)
      .map((d) => [
        d.id,
        d.date,
        d.rows.filter((r) => r.status === "rejected").map((r) => r.id),
        d.bank === "vtb"
          ? d.rows.filter((r) => r.approved).map((r) => r.id)
          : null,
      ]),
  ]);
}

export const minimum = "Минимум для каждой строки";
export const fit = "По лимитам";
export const label = (r) => r.plan + (r.addon ? " + " + r.addon : "");
export const choices = (plans) =>
  Object.fromEntries([...new Set([fit, minimum, ...plans])].map((x) => [x, x]));
export const titleFor = (p) =>
  p.name ||
  p.profile.segment +
    " · " +
    Number(p.profile.income).toLocaleString("ru-RU") +
    " ₽ · " +
    p.profile.payments +
    " плат.";
export const cent = (x) => Math.round(x * 100) / 100;
export const comparable = (r) => !!r && !r.estimate && !r.missingFee;
export const available = (r, access) =>
  !r.missingFee && (!access || r.access === "all" || r.access === access);
export function pick(rows, bank, mode, access = "") {
  const candidates = rows.filter(
    (r) =>
      r.bank === bank &&
      available(r, access) &&
      ([fit, minimum].includes(mode) || label(r) === mode),
  );
  return candidates.sort(
    (a, b) =>
      Number(!!a.estimate) - Number(!!b.estimate) ||
      (mode === fit ? a.paid.length - b.paid.length : 0) ||
      a.total - b.total ||
      label(a).localeCompare(label(b), "ru"),
  )[0];
}
export function compare(p, rows, banks, access, mode, fixed = {}) {
  const variants = rows.filter((r) => r.profile === p.id);
  const offers = Object.fromEntries(
    banks.map((k) => [k, pick(variants, k, fixed[k] || mode, access)]),
  );
  const alfa = offers.alfa;
  const rivals = Object.values(offers)
    .filter((r) => comparable(r) && r.bank !== "alfa")
    .sort((a, b) => a.total - b.total);
  const best = rivals[0];
  const rank =
    comparable(alfa) && best
      ? 1 + rivals.filter((r) => Number(r.total) < Number(alfa.total)).length
      : null;
  return {
    p,
    offers,
    alfa,
    best,
    rank,
    count: rivals.length + Number(comparable(alfa)),
    gap: rank ? cent(alfa.total - best.total) : null,
  };
}
export function cause(a, b, labels) {
  if (!a || !b) return "";
  const parts = Object.keys(labels)
    .map((k) => [k, cent(a.costs[k] - b.costs[k])])
    .filter(([, d]) => d);
  if (!parts.length) return "Расходы по всем операциям совпадают.";
  const sum = cent(a.total - b.total);
  const [k, v] = parts.sort((x, y) => (sum < 0 ? 1 : -1) * (x[1] - y[1]))[0];
  const rest = cent(sum - v);
  const amount = (v) => Math.abs(v).toLocaleString("ru-RU") + " ₽";
  const main =
    "По статье «" +
    labels[k] +
    "» в Альфе на " +
    amount(v) +
    (v > 0 ? " дороже." : " дешевле.");
  if (!rest) return main;
  return (
    main +
    " По остальным статьям в сумме " +
    (rest > 0 ? "доплата " : "экономия ") +
    amount(rest) +
    "."
  );
}
