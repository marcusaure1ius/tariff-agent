import React from "react";
import { money } from "./ui";
import "./paymentOption.css";

export function PaymentOption({ option: o }) {
  if (!o) return null;
  return (
    <section className="paymentOption" aria-label="Варианты оплаты платежей">
      <strong>
        Платежи в другие банки · {o.payments.toLocaleString("ru-RU")} шт.
      </strong>
      <dl className="paymentDelta">
        <dt>
          Включено {o.included}, остальные по {money(o.extraPrice)}
        </dt>
        <dd>{money(o.baseline)}</dd>
        <dt>
          Лимит на {o.limit} шт.
          {o.extra > 0 && (
            <>
              {" "}
              за {money(o.fee)} и ещё {o.extra.toLocaleString("ru-RU")} ×{" "}
              {money(o.extraPrice)}
            </>
          )}
        </dt>
        <dd>{money(o.cost)}</dd>
        <dt>Разница по платежам</dt>
        <dd>{money(o.difference)}</dd>
      </dl>
      <span>{o.scope}</span>
    </section>
  );
}
