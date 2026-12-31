import React, { useEffect, useRef, useState } from "react";
import { api, date, External, Panel, useApp } from "./ui";
import { termLabel } from "./noticeSearch";
import "./official-pages.css";

export function PageVersions({ bank }) {
  const { db, show } = useApp();
  const items = (db.officialPages || []).filter(
    (e) => e.bank === bank && e.active,
  );
  if (!items.length) return null;
  return (
    <details className="sourceRegistry pageVersions">
      <summary>Условия на сайте · {items.length}</summary>
      {items.map((p) => (
        <div key={p.id}>
          <button
            className="link"
            onClick={() => show({ type: "official", id: p.id })}
          >
            {p.title}
          </button>
          <small>
            {[
              p.region,
              p.segment,
              "Получено " + date(p.last, true),
              p.clipped && "Сохранены фрагменты",
              p.previous ? "Есть история" : "Первое наблюдение",
            ]
              .filter(Boolean)
              .join(" · ")}
          </small>
        </div>
      ))}
    </details>
  );
}

function PublishedChanges({ page, selectedTerms = [] }) {
  const deposits = !!page.termChanges?.length;
  const rows = deposits
    ? page.termChanges
        .map((row) => ({
          plan: row.plan,
          service: termLabel(row),
          selected: selectedTerms.includes(row.plan + " · " + termLabel(row)),
          before: [row.before],
          after: [row.after],
        }))
        .sort((a, b) => Number(b.selected) - Number(a.selected))
    : page.packageChanges;
  return (
    <section
      className="pagePrices"
      aria-label={deposits ? "По срокам депозита" : "По пакетам РКО"}
    >
      <p>
        {deposits && page.termChanges[0].amountRange
          ? "Ставки на сайте зависят от суммы и срока. Для суммы на границе проверьте оба соседних столбца. Окончательную ставку уточните в договоре."
          : deposits
            ? "Изменились годовые ставки на сайте. Точные условия банк покажет в заявке."
            : "Банк изменил данные на странице. Для расчёта сверьте тарифный сборник и регион."}
      </p>
      {rows.map(({ plan, service, before, after, selected }) => (
        <article key={plan + " · " + service}>
          <b>
            {plan} · {service}
            {selected && <span className="pageSearchHit">По запросу</span>}
          </b>
          <div
            className={
              before.length === 1 &&
              before[0].length < 14 &&
              after[0].length < 14
                ? "pagePair concise"
                : "pagePair"
            }
          >
            <div className="priorText">
              <b>Было</b>
              {before.map((x, i) => (
                <p key={i} className={x === after[i] ? "" : "pageNumber"}>
                  {x}
                </p>
              ))}
            </div>
            <div className="currentText">
              <b>Стало</b>
              {after.map((x, i) => (
                <p key={i} className={x === before[i] ? "" : "pageNumber"}>
                  {x}
                </p>
              ))}
            </div>
          </div>
        </article>
      ))}
    </section>
  );
}

export function OvernightMinimum({ value, onOpen }) {
  if (!value) return null;
  return (
    <section
      className="pagePrices overnightMinimum"
      aria-label="Минимальная сумма овернайта"
    >
      <h4>Овернайт · минимальная сумма</h4>
      <p className={value.pending ? "pageWarning" : ""}>{value.summary}</p>
      {!value.pending && (
        <>
          {value.rows.map((r) => (
            <article key={r.label}>
              <b>{r.label}</b>
              {r.previous ? (
                <div className="pagePair concise">
                  <div className="priorText">
                    <b>Было</b>
                    <p>{r.previous}</p>
                  </div>
                  <div className="currentText">
                    <b>Стало</b>
                    <p className="pageNumber">{r.amount}</p>
                  </div>
                </div>
              ) : (
                <p className="pageNumber">{r.amount}</p>
              )}
            </article>
          ))}
          {value.skipped && (
            <p>
              В промежуточной редакции сверить оба раздела не удалось.
              Сравниваем с последней согласованной парой сумм.
            </p>
          )}
          {value.previous && (
            <button className="link" onClick={() => onOpen(value.previous)}>
              Лимиты от {date(value.previousAt, true)} МСК
            </button>
          )}
          <details>
            <summary>Сверить две цитаты</summary>
            {value.quotes.map((quote, i) => (
              <div key={i}>
                <b>
                  {i
                    ? "Короткий депозит без пополнения"
                    : "Ответ банка об овернайте"}
                </b>
                <pre>{quote}</pre>
              </div>
            ))}
          </details>
        </>
      )}
    </section>
  );
}

export function PagePanel({ id, onDismiss, selectedTerms, initialPlan }) {
  const { bankName } = useApp();
  const [history, visit] = useState([id]);
  const current = history[history.length - 1];
  const [page, setPage] = useState(null);
  const [error, fail] = useState("");
  useEffect(() => {
    let active = true;
    fail("");
    api("sources/pages/" + encodeURIComponent(current))
      .then((data) => {
        if (active) setPage(data);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [current]);
  const p = page?.id === current ? page : null;
  return (
    <Panel title="Условия на сайте" onDismiss={onDismiss}>
      <section className="pageVersion">
        {history.length > 1 && (
          <button
            type="button"
            className="link"
            onClick={() => visit(history.slice(0, -1))}
          >
            К новой редакции
          </button>
        )}
        {error ? (
          <p role="alert">{error}</p>
        ) : !p ? (
          <p role="status">Загружаем редакцию…</p>
        ) : (
          <div key={current}>
            <small>
              {[bankName(p.bank), p.region, p.segment]
                .filter(Boolean)
                .join(" · ")}
            </small>
            <h3>{p.title}</h3>
            <External href={p.url}>Открыть страницу банка</External>
            <p>
              Радар увидел эту редакцию {date(p.first, true)} МСК
              {p.last !== p.first &&
                " и повторно получил её " + date(p.last, true) + " МСК"}
              . Дата наблюдения может отличаться от даты вступления условий в
              силу.
            </p>
            <OvernightMinimum
              value={p.overnightSummary}
              onOpen={(ref) => visit([...history, ref])}
            />
            {p.previous && (
              <div className="versionDiff">
                <h4>Что изменилось</h4>
                {p.previousUnavailable ? (
                  <p className="pageWarning">
                    Предыдущую копию не удалось прочитать. Сравнение временно
                    недоступно. Ниже можно проверить текущий текст.
                  </p>
                ) : (
                  <>
                    <button
                      className="link"
                      onClick={() => visit([...history, p.previous])}
                    >
                      Предыдущая редакция от {date(p.previousDate, true)}
                    </button>
                    <EditionContext page={p} />
                  </>
                )}
                {!p.previousUnavailable &&
                  (p.packageChanges?.length > 0 || p.termChanges?.length > 0 ? (
                    <>
                      <PublishedChanges
                        page={p}
                        selectedTerms={id === p.id ? selectedTerms : undefined}
                      />
                      <details>
                        <summary>Разница в тексте страницы</summary>
                        <TextChanges p={p} />
                      </details>
                    </>
                  ) : (
                    <TextChanges p={p} />
                  ))}
              </div>
            )}
            <PageContents
              page={p}
              initialPlan={p.id === id ? initialPlan : ""}
            />
          </div>
        )}
      </section>
    </Panel>
  );
}

const linesLabel = ({ line, lines }) =>
  lines.length === 1
    ? "Строка " + line
    : "Строки " + line + "–" + (line + lines.length - 1);

function Excerpt({ text, selected, restore }) {
  const jump = useRef(null);
  useEffect(() => {
    if (selected && jump.current) {
      jump.current.focus({ preventScroll: true });
      jump.current.scrollIntoView({ block: "center", inline: "nearest" });
    }
  }, [selected]);
  if (!selected) return <pre className="termsText">{text}</pre>;
  const start = selected.line - 1;
  const lines = text.split("\n");
  const end = start + selected.lines.length;
  return (
    <div className="pageEvidence">
      <div>
        <b>
          {selected.plan} · {selected.service}
        </b>
        <button type="button" className="link" onClick={restore}>
          К таблице
        </button>
      </div>
      <pre className="termsText">
        {start ? lines.slice(0, start).join("\n") + "\n" : ""}
        <mark ref={jump} tabIndex={-1} aria-label={linesLabel(selected)}>
          {lines.slice(start, end).join("\n")}
        </mark>
        {end < lines.length ? "\n" + lines.slice(end).join("\n") : ""}
      </pre>
    </div>
  );
}

export function PageContents({ page, initialPlan }) {
  const [plan, setPlan] = useState(() =>
    page.packageTerms?.some((row) => row.plan === initialPlan)
      ? initialPlan
      : "",
  );
  const [selected, select] = useState(null);
  const trigger = useRef(null);
  const rows = page.packageTerms || [];
  const plans = [...new Set(rows.map((r) => r.plan))];
  const visible = rows.filter((r) => !plan || r.plan === plan);
  return (
    <>
      {rows.length > 0 && (
        <section
          className="pagePackages"
          aria-label="Условия РКО в этой редакции"
        >
          <h4>Условия РКО на странице</h4>
          <p>
            Лимиты и комиссии из сохранённой копии. Для расчёта сверьте тарифный
            сборник, регион и дату действия.
          </p>
          {plans.length > 1 && (
            <label>
              Пакет РКО
              <select
                value={plan}
                onChange={(e) => {
                  setPlan(e.target.value);
                  select(null);
                }}
              >
                <option value="">Все пакеты</option>
                {plans.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </label>
          )}
          {plans
            .filter((p) => !plan || plan === p)
            .map((p) => (
              <table key={p}>
                <caption>{p}</caption>
                <thead>
                  <tr>
                    <th scope="col">Услуга</th>
                    <th scope="col">На сайте банка</th>
                  </tr>
                </thead>
                <tbody>
                  {visible
                    .filter((r) => r.plan === p)
                    .map((r) => (
                      <tr key={r.line}>
                        <th scope="row">{r.service}</th>
                        <td>
                          {r.lines.map((line, i) => (
                            <div key={i}>
                              {line
                                .split(
                                  /(\d+(?: \d{3})*(?:[,.]\d+)?(?: ₽(?:\/мес)?|%))/g,
                                )
                                .map((part, j) =>
                                  j % 2 ? (
                                    <span className="pageQuotedValue" key={j}>
                                      {part}
                                    </span>
                                  ) : (
                                    part
                                  ),
                                )}
                            </div>
                          ))}
                          <button
                            type="button"
                            className="link"
                            onClick={(e) => {
                              trigger.current = e.currentTarget;
                              select({ ...r });
                            }}
                            aria-label={
                              linesLabel(r) + " · " + r.plan + " · " + r.service
                            }
                          >
                            {linesLabel(r)}
                          </button>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            ))}
        </section>
      )}
      <h4>{page.clipped ? "Сохранённые фрагменты" : "Текст с условиями"}</h4>
      {!rows.length && (
        <p>
          При расхождении приоритет у тарифного сборника. Текст страницы сам по
          себе не подтверждает ставку.
        </p>
      )}
      <Excerpt
        text={page.text}
        selected={selected}
        restore={() => {
          select(null);
          trigger.current?.focus();
        }}
      />
      <small>SHA-256 · {page.hash}</small>
    </>
  );
}

function EditionContext({ page }) {
  const { clipped, previousClipped, previousTitle } = page;
  return (
    <>
      {previousTitle && previousTitle !== page.title && (
        <p>Прежний заголовок страницы — «{previousTitle}».</p>
      )}
      {page.addressChanged && <p>Изменился адрес источника или страницы.</p>}
      {previousClipped !== undefined && clipped !== previousClipped && (
        <p className="pageWarning">
          {clipped
            ? "Теперь сохранились только фрагменты. Часть ограничений могла остаться за их пределами."
            : "В прошлый раз сохранились только фрагменты. В этой копии удалось прочитать весь блок условий."}
        </p>
      )}
    </>
  );
}

function TextChanges({ p }) {
  return (
    <>
      {p.removed.length > 0 && (
        <div className="priorText">
          <b>Было</b>
          <pre>{p.removed.join("\n")}</pre>
        </div>
      )}
      {p.added.length > 0 && (
        <div className="currentText">
          <b>Стало</b>
          <pre>{p.added.join("\n")}</pre>
        </div>
      )}
      {p.limited && (
        <small>
          Первые 30 строк каждого списка. Остальное доступно в тексте редакции.
        </small>
      )}
      {!p.added.length && !p.removed.length && (
        <p>
          {p.sameText
            ? "Сохранённый текст совпадает с предыдущей копией."
            : "Изменился порядок строк или адрес страницы."}
        </p>
      )}
    </>
  );
}
