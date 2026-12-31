export function elapsed(n) {
  if (n == null) return "—";
  const h = Math.floor(n / 3600),
    m = Math.floor(n / 60) % 60;
  return h ? h + " ч " + m + " мин" : m ? m + " мин" : n + " с";
}
