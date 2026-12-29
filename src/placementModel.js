export const titles = {
  savings: "Накопительный счёт",
  deposit: "Депозит",
  overnight: "Овернайт",
  tax: "Налоговая копилка",
};
export const methods = {
  opening: "Входящий остаток",
  daily_min: "Минимум за день",
  minimum: "Минимум за месяц",
  average: "Средний за месяц",
};
export const kinds = {
  sales: "Выручка",
  expense: "Расход",
  own: "Свои средства",
  refund: "Возврат",
  credit: "Кредит",
  interest: "Проценты",
  cash: "Внесение наличных",
  release: "Возврат из резерва",
};
const rubles = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const short = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const pct = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });
export const units = { RUB: "₽", USD: "$", EUR: "€", CNY: "¥" };
export const value = (v, unit = "₽", compact = false) =>
  v == null ? "—" : (compact ? short : rubles).format(+v) + " " + unit;
export const rate = (v) => (v == null ? "—" : pct.format(+v) + "%");
export const day = (v) =>
  v ? v.slice(0, 10).split("-").reverse().join(".") : "—";
export const shiftDay = (d, n) => {
  const start = new Date(d + "T00:00:00Z");
  if (
    !Number.isFinite(start.getTime()) ||
    !Number.isInteger(+n) ||
    Math.abs(+n) > 730
  )
    return "";
  start.setUTCDate(start.getUTCDate() + Number(n));
  return start.toISOString().slice(0, 10);
};
export const effectiveRate = (r) =>
  r.rate != null
    ? rate(r.rate)
    : r.rateLow != null
      ? rate(r.rateLow) + " – " + rate(r.rateHigh)
      : "—";
export const initial = (product, today, bank = "") => ({
  product,
  start: today,
  days: product === "overnight" ? "1" : "30",
  currency: "RUB",
  amount: product === "tax" ? "0" : "1000000",
  time: "12:00",
  share: "6",
  reserve: "0",
  early: "",
  eligible: "ip",
  profile: "",
  promo: false,
  banks: bank ? [bank] : [],
  flows:
    product === "tax" ? [{ kind: "sales", day: today, amount: "100000" }] : [],
  custom: false,
  apr: "",
  method: "opening",
  introRate: "",
  introDays: "30",
  compound: false,
  customTransfer: "each",
});
const classified = (a) => {
  const v = String(a).trim().replace(/\s/g, "").replace(",", ".");
  if (!/^\d{1,14}(\.\d{1,2})?$/.test(v))
    throw Error("Введите сумму с точностью до копейки");
  return v;
};
const percent = (a) => {
  const v = String(a).trim().replace(",", ".");
  if (!/^\d{1,3}(\.\d{1,6})?$/.test(v) || +v > 100)
    throw Error("Укажите процент от 0 до 100");
  return v;
};
const scale = (x) => ({ tiers: [{ rate: percent(x) }] });
export function requestOf(form) {
  const { product, start, currency, eligible, time, flows, banks } = form;
  const end = shiftDay(start, form.days),
    days = Number(form.days);
  if (!start || !end || days < 1 || days > 730)
    throw Error("Проверьте дату и срок от 1 до 730 дней");
  const amount = classified(form.amount);
  if (product !== "tax" && +amount === 0)
    throw Error("Укажите положительную сумму размещения");
  const scenario = { product, start, amount, days, currency, eligible, time };
  if (product === "deposit" && form.early) {
    if (form.early <= start || form.early >= end)
      throw Error("Дата досрочного возврата должна быть внутри срока");
    scenario.early = form.early;
  }
  if (product === "savings" || product === "tax") {
    scenario.flows = flows.map((f) => {
      if (!f.day || f.day < start || f.day > end)
        throw Error("Операции должны попадать в период расчёта");
      const amount = classified(f.amount);
      if (+amount === 0) throw Error("Укажите положительную сумму операции");
      return { ...f, amount };
    });
  }
  if (product === "tax") {
    scenario.share = percent(form.share);
    if (+scenario.share === 0)
      throw Error("Укажите ненулевой процент отчислений");
    scenario.reserve = classified(form.reserve);
    if (+scenario.reserve > 0 && !start.endsWith("-01"))
      throw Error("Для начального резерва выберите первое число месяца");
  }
  if (product === "savings") scenario.promo = form.promo;
  let hypothesis = null;
  if (form.custom) {
    hypothesis = { product, currency, payment: "end" };
    if (product === "overnight") {
      hypothesis.windows = [
        { start: "00:00", end: "23:59", rate: percent(form.apr) },
      ];
      hypothesis.shift = true;
    } else if (product === "deposit") {
      hypothesis.terms = [{ days, rate: percent(form.apr) }];
      if (scenario.early) hypothesis.early_rate = percent(form.apr);
    } else {
      if (product === "tax") {
        hypothesis.transfer = form.customTransfer;
        hypothesis.exclude = ["own", "credit", "interest", "cash", "refund"];
      }
      if (form.apr !== "" || product === "savings")
        hypothesis.base = scale(form.apr);
      hypothesis.method = form.method;
      hypothesis.payment = "monthly";
      hypothesis.compound = form.compound;
      if (product === "savings" && form.promo && form.introRate !== "") {
        hypothesis.intro = scale(form.introRate);
        hypothesis.intro_days = Number(form.introDays);
      }
    }
  }
  return { scenario, banks, hypothesis };
}
