import React, { useEffect, useState } from "react";
import { FlaskConical } from "lucide-react";
import { api, External, money, useApp } from "./ui";
import { label } from "./portraitModel";

const fields = {
  monthly: "Плата за пакет",
  subscription: "Цена подписки",
  payments: "Бесплатные платежи ЮЛ",
  volume: "Лимит подписки",
  own: "Лимит переводов себе",
  person: "Лимит переводов другим физлицам",
  cash: "Бесплатное снятие",
  rate: "Первая ставка по переводам другим физлицам",
  shared: "Лимиты переводов и снятия",
};
const value = (key, n) =>
  n == null
    ? "по поступлениям"
    : key === "shared"
      ? n
        ? "общий"
        : "раздельные"
      : key === "rate"
        ? n.toLocaleString("ru-RU") + "%"
        : key === "payments"
          ? n.toLocaleString("ru-RU") + " шт."
          : money(n);
const delta = (gap) =>
  Number(gap) === 0
    ? "цена совпадёт"
    : "Альфа будет на " +
      money(Math.abs(gap)) +
      (gap > 0 ? " дороже" : " дешевле");
const restrictions = {
  new: " · для новых клиентов с годовой выручкой до 350 млн ₽ при выполнении условий банка",
  existing: " · только для действующих клиентов",
};

export function useAdvice(query, data) {
  const [result, set] = useState(null);
  const key = query && JSON.stringify(query);
  useEffect(() => {
    if (!key) return;
    let stale = false;
    const timer = setTimeout(
      () =>
        api("profiles/insights", JSON.parse(key))
          .then((rows) => {
            if (!stale) set({ key, data, rows });
          })
          .catch(() => {
            if (!stale)
              set({
                key,
                data,
                error: "Не удалось проверить гипотезу. Обновите расчёт.",
              });
          }),
      100,
    );
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [key, data]);
  if (!key) return { rows: data.insights };
  return result?.key === key && result.data === data ? result : {};
}

export function Advice({
  insight,
  alfa,
  best,
  labels,
  error,
  simulate,
  details = false,
}) {
  const { bankName } = useApp();
  if (error) return <p role="alert">{error}</p>;
  if (!insight) return <p role="status">Проверяем условия…</p>;
  const { alfa: base, rivals, proposal, alternative, status } = insight;
  const target = rivals?.[0];
  if (
    !target ||
    base.label !== label(alfa) ||
    Number(base.total) !== Number(alfa.total) ||
    best.bank !== target.bank ||
    label(best) !== target.label ||
    Number(best.total) !== Number(target.total)
  )
    return <p>Пакеты или цены изменились. Обновите сравнение.</p>;
  const leading = status === "lead";
  const others = rivals.filter((r) => Number(r.gap) >= 0);
  return (
    <section className="portraitAdvice">
      {base.access !== "all" && (
        <small>Пакет Альфы{restrictions[base.access]}.</small>
      )}
      {target.access === "existing" && (
        <small>Пакет конкурента доступен только действующим клиентам.</small>
      )}
      {target.estimate && (
        <small>
          Предварительная оценка по уведомлению банка. Проверьте стоимость
          снятия.
        </small>
      )}
      {alternative && (
        <p>
          {Number(alternative.gap) < 0 && (
            <strong>Достаточно сменить пакет. </strong>
          )}
          На пакете Альфы «{alternative.label}» стоимость составит{" "}
          <b>{money(alternative.total)}</b>
          {restrictions[alternative.access]}.{" "}
          {Number(alternative.gap) > 0
            ? "Останется разрыв в " + money(alternative.gap)
            : Number(alternative.gap) === 0
              ? "Цена уже совпадает"
              : "Это на " + money(-alternative.gap) + " дешевле конкурента"}
          .
        </p>
      )}
      {leading ? (
        <p>
          Снижать цену для этого портрета не требуется. Преимущество перед
          банком «{bankName(target.bank)}» — <b>{money(-target.gap)}</b> в
          месяц.
        </p>
      ) : (
        <>
          {Number(target.total) === 0 && (
            <p>У конкурента 0 ₽. Можно только сравняться по цене.</p>
          )}
          {proposal ? (
            <>
              <strong>
                {alternative && Number(alternative.gap) < 0
                  ? "Если сохранить"
                  : "Гипотеза для"}{" "}
                «{base.label}»
              </strong>
              <dl>
                {proposal.changes.map(({ key, before, after }) => (
                  <div key={key}>
                    <dt>{fields[key]}</dt>
                    <dd>
                      {value(key, before)} → <b>{value(key, after)}</b>
                    </dd>
                  </div>
                ))}
              </dl>
              <p>
                Итого <b>{money(proposal.after)}/мес.</b> —{" "}
                {delta(proposal.gap)}.
                {!proposal.reached && " Проверенных изменений недостаточно."}
              </p>
              {simulate && (
                <button
                  className="link"
                  onClick={() => simulate(proposal.hypothesis)}
                >
                  <FlaskConical size={15} />
                  Проверить в симуляторе
                </button>
              )}
            </>
          ) : (
            Number(base.total) > 0 && (
              <p>
                В симуляторе не нашлось изменений, снижающих цену. Проверьте
                условия по основным статьям расходов.
              </p>
            )
          )}
        </>
      )}
      {details && (
        <details>
          <summary>
            {others.length
              ? "Где Альфа дороже или наравне · " + others.length
              : "Из чего складывается преимущество"}
          </summary>
          <small>
            Разница за месяц. Плюс означает, что в Альфе дороже, минус —
            дешевле.
          </small>
          {(others.length ? others : [target]).map((r) => (
            <div key={r.bank} className="feeCompare">
              <b>
                {bankName(r.bank)} · {r.label}
                {r.estimate && " · предварительно"}
                {restrictions[r.access]}
              </b>
              <dl>
                {Object.entries(r.fees).map(([k, v]) => (
                  <div key={k}>
                    <dt>{labels[k]}</dt>
                    <dd>
                      {v > 0 ? "+" : ""}
                      {money(v)}
                    </dd>
                  </div>
                ))}
                <div>
                  <dt>Итого</dt>
                  <dd>
                    <b>
                      {r.gap > 0 ? "+" : ""}
                      {money(r.gap)}
                    </b>
                  </dd>
                </div>
              </dl>
            </div>
          ))}
        </details>
      )}
      {alternative && (
        <details>
          <summary>Условия альтернативного пакета Альфы</summary>
          <div className="proof">
            {alternative.evidence.map((e) => (
              <External key={e.url} href={e.url}>
                {e.title} · {e.loc}
              </External>
            ))}
          </div>
        </details>
      )}
    </section>
  );
}
