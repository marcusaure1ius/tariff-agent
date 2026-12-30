import React from "react";
import { Logo, dayLabel, date, useApp } from "./ui";
import { FileText } from "lucide-react";
import { diff, number, rub, percent } from "./CostHistory";

function Sources({ row }) {
  return (
    <div className="ixSources">
      {row.evidence.map((doc) => {
        const pages = new Set(doc.locs);
        if (row.pro && doc === row.evidence[0])
          row.pro.pages.forEach((p) => pages.add("Стр. " + p));
        if (row.transfer && doc === row.evidence[0])
          row.transfer.pages.forEach((p) => pages.add("Стр. " + p));
        const href = "/api/file/" + encodeURIComponent(doc.id);
        return (
          <div key={doc.id}>
            <a className="ixDoc" target="_blank" rel="noreferrer" href={href}>
              <FileText size={17} />
              {doc.title}
            </a>
            <p>
              {doc.start
                ? "В силе с " + dayLabel(doc.start)
                : "Начало действия не подтверждено"}
              {doc.end ? " до " + dayLabel(doc.end) : ""}
              {doc.issue && " · Редакция от " + dayLabel(doc.issue)} · Получен{" "}
              {date(doc.received, true)} МСК
            </p>
            {doc.scopeNote && <p>{doc.scopeNote}</p>}
            <div className="ixLinks">
              {[...pages].map((loc) => {
                const page = loc.match(/^Стр\. (\d+)$/)?.[1];
                return (
                  <a
                    target="_blank"
                    key={loc}
                    rel="noreferrer"
                    href={href + (page ? "#page=" + page : "")}
                  >
                    {loc}
                  </a>
                );
              })}
            </div>
            <details>
              <summary>Контрольная сумма SHA-256</summary>
              <code>{doc.hash}</code>
            </details>
          </div>
        );
      })}
    </div>
  );
}

function Breakdown({ row, labels }) {
  return (
    <>
      {row.warnings?.map((w, i) => (
        <p key={i} className="ixWarning">
          Сбой обновления{w.attempted ? " · " + date(w.attempted, true) : ""}.
          Последнее получение · {date(w.observed, true)} МСК.
        </p>
      ))}
      <div className="ixScroll">
        <table className="ixBreak">
          <thead>
            <tr>
              <th>Услуга</th>
              <th>За месяц</th>
              {row.services && (
                <>
                  <th>Изменение</th>
                  <th>Индекс</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {Object.entries(labels).map(([k, label]) => {
              const cost = row.costs[k];
              const part = row.services?.[k];
              const extra =
                k === "subscription"
                  ? row.transfer
                  : k === "pro"
                    ? row.pro
                    : null;
              const text = extra
                ? extra.title + " · " + extra.reason
                : row.terms?.[k];
              return (
                <tr key={k}>
                  <th>
                    {label}
                    {text && (
                      <details>
                        <summary>Условия</summary>
                        <small>{text}</small>
                      </details>
                    )}
                  </th>
                  <td>{rub(cost)}</td>
                  {row.services && (
                    <>
                      <td>{diff(part?.delta)}</td>
                      <td>{number(part?.index)}</td>
                    </>
                  )}
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <th>Всего</th>
              <td>{rub(row.total)}</td>
              {row.services && <td colSpan={2} />}
            </tr>
          </tfoot>
        </table>
      </div>
      {row.transfer && (
        <p>
          <b>{row.transfer.title}</b> · {row.transfer.reason}. Полная плата{" "}
          {rub(row.transfer.regular)}.
        </p>
      )}
      {row.pro && (
        <p>
          <b>{row.pro.title}</b> · {row.pro.reason}. Полная плата{" "}
          {rub(row.pro.regular)}, включая НДС {row.pro.vat} %.{" "}
          <a
            href={row.pro.source}
            className="link"
            target="_blank"
            rel="noreferrer"
          >
            Подписка
          </a>{" "}
          ·{" "}
          <a
            className="link"
            target="_blank"
            rel="noreferrer"
            href={row.pro.vatSource}
          >
            ФНС
          </a>
        </p>
      )}
      {row.note && <p className="ixMuted">{row.note}</p>}
      <Sources row={row} />
    </>
  );
}

const keyOf = (r) => JSON.stringify([r.plan, r.addon, Boolean(r.pro)]);
export function FixedOffer({ data, bank, update }) {
  const options = data.firstChoices[bank] || [];
  const selection = data.query.fixed[bank];
  if (data.query.mode !== "fixed") return null;
  return (
    <label className="ixField">
      Сочетание на начало периода
      <select
        value={selection ? keyOf(selection) : ""}
        onChange={(e) => {
          const choice = options.find((r) => keyOf(r) === e.target.value);
          const fixed = { ...data.query.fixed };
          if (!choice) delete fixed[bank];
          else
            fixed[bank] = {
              plan: choice.plan,
              addon: choice.addon,
              pro: choice.pro,
            };
          update(fixed);
        }}
      >
        <option value="">Самое выгодное на начало</option>
        {selection && !options.some((r) => keyOf(r) === keyOf(selection)) && (
          <option value={keyOf(selection)}>
            {selection.plan} · недоступно
          </option>
        )}
        {options.map((r) => (
          <option key={keyOf(r)} value={keyOf(r)}>
            {r.title}
          </option>
        ))}
      </select>
    </label>
  );
}

export function CostDetail({ data, bank, update }) {
  const { bankName } = useApp();
  const row = data.detail.quotes[bank];
  const variants =
    data.detail.options[bank]?.filter((r) => !row || keyOf(r) !== keyOf(row)) ||
    [];
  const skipped = data.detail.excluded[bank] || [];
  const offered = skipped.filter((r) => r.example).length;
  const reason = data.selected.gaps[bank];
  return (
    <section className="ixDetail" aria-label="Расчёт по банку">
      <div className="ixRow">
        <h3>
          <Logo bank={bank} />
          {bankName(bank)}
        </h3>
        <small>{dayLabel(data.selected.day)}</small>
      </div>
      <FixedOffer data={data} bank={bank} update={update} />
      {row ? (
        <>
          <p>
            <strong>{row.costLabel}</strong> · {rub(row.total)}
          </p>
          <Breakdown row={row} labels={data.labels} />
        </>
      ) : (
        <p className="ixWarning">{reason}</p>
      )}
      {variants.length > 0 && (
        <details className="ixVariants">
          <summary>Другие сочетания · {variants.length}</summary>
          {variants.map((r) => (
            <details key={keyOf(r)}>
              <summary>
                {r.costLabel} · {rub(r.total)}
              </summary>
              <Breakdown row={r} labels={data.labels} />
            </details>
          ))}
        </details>
      )}
      {skipped.length > 0 && (
        <details className="ixVariants" open={!row}>
          <summary>Вне сравнения · {skipped.length}</summary>
          {offered > 0 && (
            <p>
              Показаны суммы по сохранённым редакциям. Они не участвуют в выборе
              пакета и рейтинге.
            </p>
          )}
          {skipped.map(({ plan, addon, example, reason }, i) => {
            const title = plan + (addon ? " + " + addon : "");
            return example ? (
              <details key={i}>
                <summary>
                  {example.costLabel} · {rub(example.total)}
                </summary>
                <p className="ixWarning">{reason}</p>
                <Breakdown row={example} labels={data.labels} />
              </details>
            ) : (
              <p key={i}>
                <b>{title}</b> · {reason}
              </p>
            );
          })}
        </details>
      )}
    </section>
  );
}

export function Benchmarks({ point, benchmark, setBenchmark, group, initial }) {
  const { bankName } = useApp();
  const alternatives = [
    ["median", "Медиана"],
    ["mean", "Среднее"],
    ["best", "Самый дешёвый пакет"],
    ...group.filter((k) => k !== "alfa").map((k) => [k, bankName(k)]),
  ];
  const base = point.benchmarks[benchmark];
  const value = point.values.alfa;
  const components = point.market.components;
  const solo = components.length === 1 ? bankName(components[0]) : null;
  return (
    <div className="ixStats">
      <div>
        <small>Альфа за месяц</small>
        <strong>{rub(value?.total)}</strong>
        <span>{value ? value.label : "Нет сопоставимой цены"}</span>
      </div>
      <div>
        <small>Индекс Альфы</small>
        <strong>{number(value?.index)}</strong>
        <span>
          {value?.delta == null
            ? "Нет базы"
            : initial
              ? "Начало периода"
              : diff(value.delta) + " к началу"}
        </span>
      </div>
      <div>
        <select
          aria-label="Ориентир"
          value={benchmark}
          onChange={(e) => setBenchmark(e.target.value)}
        >
          {alternatives.map(([id, label]) => (
            <option value={id} key={id}>
              {label}
            </option>
          ))}
        </select>
        <strong>{rub(base?.value)}</strong>
        <span>
          Альфа к ориентиру · {diff(base?.delta)}
          {base?.percent != null ? " (" + percent(base.percent) + ")" : ""}
        </span>
      </div>
      <div>
        <small>
          {solo
            ? "Один конкурент"
            : components.length
              ? "Рынок · база 100"
              : "Индекс рынка"}
        </small>
        <strong>{number(point.market.index)}</strong>
        <span>
          {solo
            ? solo
            : components.length
              ? "Общих банков " + components.length
              : "Нет общей базы"}
          {components.length > 0 &&
            (initial ? " · начало периода" : " · " + diff(point.market.delta))}
        </span>
      </div>
      <div>
        <small>Место Альфы</small>
        <strong>
          {point.ranks.alfa && point.count
            ? point.ranks.alfa + " из " + Object.keys(point.values).length
            : "—"}
        </strong>
        <span>
          Конкурентов {point.count} из {group.length - 1}
        </span>
      </div>
    </div>
  );
}

export function BankTable({ data, bank, change }) {
  const { bankName } = useApp();
  const p = data.selected;
  const ranked = Object.keys(p.values).length > 1;
  const order = data.members.toSorted(
    (a, b) => (p.ranks[a] ?? 99) - (p.ranks[b] ?? 99),
  );
  return (
    <section className="ixBanks">
      <div className="ixRow">
        <h3>Сравнение на {dayLabel(p.day)}</h3>
        <small>Выберите банк для разбивки</small>
      </div>
      <div className="ixScroll">
        <table>
          <thead>
            <tr>
              <th>Банк и пакет</th>
              <th>Место</th>
              <th>За месяц</th>
              <th>К началу</th>
              <th>Индекс</th>
            </tr>
          </thead>
          <tbody>
            {order.map((b) => {
              const item = p.values[b];
              return (
                <tr key={b} className={b === bank ? "ixChosen" : ""}>
                  <th>
                    <button
                      type="button"
                      aria-pressed={b === bank}
                      onClick={() => change(b)}
                    >
                      <Logo bank={b} />
                      {bankName(b)}
                    </button>
                    <small>{item?.label || p.gaps[b]}</small>
                  </th>
                  {item ? (
                    <>
                      <td>{ranked ? p.ranks[b] : "—"}</td>
                      <td>{rub(item.total)}</td>
                      <td>{diff(item.delta)}</td>
                      <td>{number(item.index)}</td>
                    </>
                  ) : (
                    <td colSpan={4}>Вне рейтинга</td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function PortfolioReport({ result }) {
  const { bankName } = useApp();
  const { point: p, query: q, notes, changes } = result;
  const rivals = Object.keys(p.values).length;
  return (
    <div className="ixReport">
      <h4>
        {q.group || "Выбранные банки"} · {dayLabel(p.day)}
      </h4>
      <p>
        {q.mode === "fixed" ? "Фиксированный пакет" : "Лучший пакет"} ·{" "}
        {q.terms.region} · с {dayLabel(q.start)} ·{" "}
        {q.profile.startsWith("ip") ? "ИП" : "ЮЛ"}{" "}
        {1 + Number(q.profile.at(-1))}
      </p>
      <div className="ixInputs">
        <span>
          Медиана <b>{rub(p.benchmarks.median.value)}</b>
        </span>
        <span>
          Среднее <b>{rub(p.benchmarks.mean.value)}</b>
        </span>
        <span>
          Минимум <b>{rub(p.benchmarks.best.value)}</b>
        </span>
        <span>
          {p.market.components.length === 1
            ? "Индекс одного банка · " + bankName(p.market.components[0])
            : "Индекс рынка"}{" "}
          <b>{number(p.market.index)}</b>
        </span>
      </div>
      {rivals > 0 && (
        <div className="ixScroll">
          <table>
            <thead>
              <tr>
                <th>Банк</th>
                <th>За месяц</th>
                <th>К началу</th>
                <th>Индекс</th>
                <th>Место</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(p.values).map(([b, v]) => (
                <tr key={b}>
                  <th>
                    {bankName(b)}
                    <small>{v.label}</small>
                  </th>
                  <td>{rub(v.total)}</td>
                  <td>{diff(v.delta)}</td>
                  <td>{number(v.index)}</td>
                  <td>{rivals > 1 ? p.ranks[b] : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <details>
        <summary>Состав, источники и изменения</summary>
        <p>{notes.join(" ")}</p>
        {p.observed && <p>Наблюдение · {date(p.observed, true)} МСК</p>}
        {Object.entries(p.gaps).map(([b, r]) => (
          <p key={b}>
            <strong>{bankName(b)}</strong> · {r}
          </p>
        ))}
        {result.preview === p.day && (
          <p>Доступна только предварительная точка за день.</p>
        )}
        {result.changesCount > changes.length && (
          <p>
            Последние {changes.length} из {result.changesCount} изменений.
          </p>
        )}
        {changes.map((m) => (
          <p key={m.bank + m.day}>
            {dayLabel(m.day)} · {bankName(m.bank)} · {m.old}
            {m.switched ? " → " + m.new : ""} · {diff(m.delta)}
          </p>
        ))}
        {result.offers?.map((row) => (
          <details key={row.bank}>
            <summary>
              {bankName(row.bank)} · {row.costLabel}
            </summary>
            <Breakdown row={row} labels={result.labels} />
          </details>
        ))}
      </details>
    </div>
  );
}
