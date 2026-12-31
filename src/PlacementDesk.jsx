import { useGroup, GroupPicker } from "./ComparisonGroups";
import React, { useState, useEffect, useRef } from "react";
import {
  ArrowRight,
  Calculator,
  ChevronDown,
  FileText,
  Plus,
  X,
  RotateCcw,
  ArrowUpRight,
  Check,
} from "lucide-react";
import { api, Btn, External, useApp, Logo, Select, date } from "./ui";
import {
  titles,
  initial,
  requestOf,
  methods,
  kinds,
  value,
  rate,
  units,
  day,
  shiftDay,
  effectiveRate,
} from "./placementModel";
import { TermOptions } from "./TermOptions";
import { fileTarget } from "./Evidence";
import "./placementDesk.css";

function Field({ label, unit, children }) {
  return (
    <div className="plField">
      <span>{label}</span>
      <div>
        {children}
        {unit && <span>{unit}</span>}
      </div>
    </div>
  );
}
function Input({ label, field, form, change, unit, type = "text", ...props }) {
  return (
    <Field label={label} unit={unit}>
      <input
        aria-label={label}
        type={type}
        inputMode={type === "text" ? "decimal" : undefined}
        value={form[field]}
        onChange={(e) => change({ [field]: e.target.value })}
        {...props}
      />
    </Field>
  );
}
function Pick({ label, field, form, change, options }) {
  return (
    <Field label={label}>
      <Select
        label={label}
        value={form[field]}
        onChange={(v) => change({ [field]: v })}
        options={options}
      />
    </Field>
  );
}

function Flows({ form, change }) {
  const { flows, product, start, days } = form;
  const options =
    product === "tax" ? kinds : { sales: "Пополнение", expense: "Снятие" };
  const update = (i, v) =>
    change({
      flows: flows.map((f, index) => (index === i ? { ...f, ...v } : f)),
    });
  return (
    <div className="plFlows">
      <div className="plHead">
        <h3>
          {product === "tax" ? "Поступления и расходы" : "Операции по счёту"}
        </h3>
        <button
          type="button"
          className="link"
          disabled={flows.length >= 366}
          onClick={() =>
            change({
              flows: [
                ...flows,
                { day: flows.at(-1)?.day || start, kind: "sales", amount: "" },
              ],
            })
          }
        >
          <Plus size={16} /> Добавить операцию
        </button>
      </div>
      {flows.map((f, i) => (
        <div className="plMovement" key={i}>
          <input
            type="date"
            aria-label={"Дата операции " + (i + 1)}
            value={f.day}
            required
            onChange={(e) => update(i, { day: e.target.value })}
            min={start}
            max={shiftDay(start, days)}
          />
          <Select
            label={"Тип операции " + (i + 1)}
            options={options}
            value={f.kind}
            onChange={(kind) => update(i, { kind })}
          />
          <input
            type="text"
            inputMode="decimal"
            placeholder="Сумма"
            aria-label={"Сумма операции " + (i + 1)}
            value={f.amount}
            required
            onChange={(e) => update(i, { amount: e.target.value })}
          />
          <button
            className="plRemove"
            aria-label={"Удалить операцию " + (i + 1)}
            type="button"
            onClick={() => change({ flows: flows.filter((_, n) => n !== i) })}
          >
            <X size={17} />
          </button>
        </div>
      ))}
      <p className="savMeta">
        {product === "tax"
          ? "Для поступлений указывайте операционный день банка. Расход списывается с расчётного счёта."
          : "Изменения входящего остатка учитываются со следующего дня."}{" "}
        Операции за один день выполняются в порядке строк.
      </p>
    </div>
  );
}
function Hypothesis({ form, change }) {
  const { product } = form;
  const flex = ["tax", "savings"].includes(product);
  return (
    <div className="plTrial">
      <label className="plCheck">
        <input
          type="checkbox"
          checked={form.custom}
          onChange={(e) => change({ custom: e.target.checked })}
        />
        Добавить свой расчёт
      </label>
      {form.custom && (
        <>
          <div className="plFields">
            <Input
              label={form.early ? "Досрочная ставка" : "Своя ставка годовых"}
              field="apr"
              unit="%"
              form={form}
              change={change}
              required={product !== "tax"}
              placeholder={product === "tax" ? "Без дохода" : "0,00"}
            />
            {product === "tax" && (
              <Pick
                label="Перевод выручки"
                field="customTransfer"
                options={{
                  each: "При поступлении",
                  next_workday: "В следующий рабочий день",
                }}
                form={form}
                change={change}
              />
            )}
            {flex && (
              <Pick
                label="База начисления"
                field="method"
                options={methods}
                form={form}
                change={change}
              />
            )}
            {product === "savings" && form.promo && (
              <>
                <Input
                  label="Промоставка"
                  field="introRate"
                  form={form}
                  change={change}
                  unit="%"
                  required
                />
                <Input
                  label="Срок акции"
                  field="introDays"
                  form={form}
                  change={change}
                  unit="дн."
                  type="number"
                  min="1"
                  max="730"
                  required
                />
              </>
            )}
            {flex && (
              <label className="plCheck">
                <input
                  type="checkbox"
                  checked={form.compound}
                  onChange={(e) => change({ compound: e.target.checked })}
                />
                Ежемесячная капитализация
              </label>
            )}
          </div>
          <p className="savMeta">
            Гипотеза видна только в этом расчёте.{" "}
            {product === "overnight"
              ? "Считаем приём весь рабочий день, возврат в следующий рабочий день."
              : product === "deposit"
                ? "Принимаем указанную дату возврата без переноса на рабочий день."
                : product === "tax"
                  ? "Отчисляем только от выручки. Доход оцениваем с первого дня после открытия."
                  : "Применяем единую ставку ко всему остатку."}
          </p>
        </>
      )}
    </div>
  );
}

function ScenarioForm({ form, change, submit, data, reset, loading }) {
  const groups = useGroup("");

  const { product, currency, start } = form;
  const fields = { form, change };
  const tax = product === "tax",
    account = product === "savings",
    fixed = !tax && !account;
  const profiles = Object.fromEntries(
    data.profiles.map((p) => [
      p.id,
      p.segment + " · " + p.band + " млн · " + p.share + "%",
    ]),
  );
  const loadProfile = (id) => {
    const selected = data.profiles.find((p) => p.id === id);
    if (!selected) return change({ profile: "" });
    const patch = {
      profile: id,
      eligible: selected.segment === "ИП" ? "ip" : "company",
      currency: "RUB",
    };
    if (tax)
      patch.flows = [
        { day: start, amount: String(selected.income), kind: "sales" },
      ];
    else patch.amount = String(selected.income);
    change(patch);
  };
  function selectDate(v) {
    const delta = (Date.parse(v.start) - Date.parse(start)) / 86400000;
    change(
      Number.isInteger(delta)
        ? {
            ...v,
            flows: form.flows.map((f) => ({
              ...f,
              day: shiftDay(f.day, delta) || v.start,
            })),
            early: form.early ? shiftDay(form.early, delta) : "",
          }
        : v,
    );
  }
  const bankLabels = Object.fromEntries(
    data.items
      .filter((i) => i.product === product)
      .map((i) => [i.bank, i.bankName]),
  );
  return (
    <form className="card plForm" onSubmit={submit}>
      <div className="plHead">
        <h2>{titles[product]}</h2>
        <button
          className="link"
          type="button"
          onClick={() => {
            groups.select("");
            reset();
          }}
        >
          <RotateCcw size={15} /> Сбросить
        </button>
      </div>
      <div className="plFields">
        <Field label="Портрет клиента">
          <Select
            label="Портрет клиента"
            options={{ "": "Свои значения", ...profiles }}
            onChange={loadProfile}
            value={form.profile}
          />
        </Field>
        <Pick
          {...fields}
          field="eligible"
          label="Тип клиента"
          options={{ ip: "ИП", company: "Юридическое лицо" }}
        />
        <Input
          {...fields}
          field="amount"
          label={tax ? "На расчётном счёте" : "Сумма размещения"}
          unit={units[currency]}
          required
        />
        <Pick
          {...fields}
          field="currency"
          label="Валюта"
          options={{
            RUB: "RUB · рубль",
            USD: "USD · доллар",
            EUR: "EUR · евро",
            CNY: "CNY · юань",
          }}
        />
        <Input
          {...fields}
          field="start"
          type="date"
          min="2000-01-01"
          max="2095-12-31"
          label={fixed ? "Дата размещения" : "Начало периода"}
          change={selectDate}
          required
        />
        {product !== "overnight" && (
          <Input
            {...fields}
            field="days"
            label="Срок"
            type="number"
            unit="дн."
            min="1"
            max="730"
            required
          />
        )}
        {fixed && (
          <Input
            {...fields}
            field="time"
            label="Регистрация, МСК"
            type="time"
            required
          />
        )}
        {product === "deposit" && (
          <Input
            {...fields}
            field="early"
            label="Досрочный возврат"
            type="date"
            min={shiftDay(start, 1)}
            max={shiftDay(start, Number(form.days) - 1)}
          />
        )}
        {tax && (
          <>
            <Input
              {...fields}
              field="share"
              label="Доля отчислений"
              unit="%"
              required
            />
            <Input
              {...fields}
              field="reserve"
              label="Начальный резерв"
              unit={units[currency]}
              required
            />
          </>
        )}
        {account && (
          <label className="plCheck">
            <input
              type="checkbox"
              checked={form.promo}
              onChange={(e) => change({ promo: e.target.checked })}
            />
            Доступна акция для новых клиентов
          </label>
        )}
        <Field label="Банки">
          <Select
            label="Банки для сравнения"
            multiple
            value={form.banks}
            placeholder="Все банки"
            options={bankLabels}
            valueRenderer={() =>
              form.banks.length === 0
                ? "Все банки"
                : form.banks.length === 1
                  ? bankLabels[form.banks[0]]
                  : "Выбрано · " + form.banks.length
            }
            onChange={(banks) => {
              groups.select("");
              change({ banks });
            }}
          />
        </Field>
      </div>
      <GroupPicker
        directory={groups}
        allowEmpty="Все или вручную"
        label="Группа банков для размещения"
        onChange={(id) =>
          change({ banks: groups.groups.find((g) => g.id === id)?.banks || [] })
        }
      />
      {form.profile && (
        <p className="savMeta">
          Скопировали месячные поступления портрета как{" "}
          {tax ? "один платёж" : "исходную сумму для проверки"}. Свободный
          остаток уточните вручную. Изменения останутся в этом сценарии.
        </p>
      )}
      {!fixed && <Flows {...fields} />}
      <Hypothesis {...fields} />
      <div className="plHead plSubmit">
        <p className="savMeta">
          Сценарий с {day(start)} по{" "}
          {day(form.early || shiftDay(start, form.days))}
          {fixed ? " до переноса выходных" : ""}
        </p>
        <Btn
          icon={Calculator}
          type="submit"
          view="primary"
          loading={loading}
          disabled={loading}
        >
          Сравнить условия
        </Btn>
      </div>
    </form>
  );
}

function Table({ headers, rows, stacked = false }) {
  if (!rows.length) return null;
  return (
    <div className="plScroll" tabIndex={0}>
      <table className="plTable">
        <thead>
          <tr>
            {headers.map((h) => (
              <th key={h} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((x, j) => (
                <td key={j} data-heading={stacked ? headers[j] : undefined}>
                  {x}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
const range = (a, b) => (a === b ? day(a) : day(a) + " – " + day(b));

function Statement({ r, unit }) {
  if (!r.availableForPlacement)
    return (
      <p className="plWarn">
        {r.reason}
        {r.nextDay ? " Следующий приём · " + day(r.nextDay) : ""}
      </p>
    );
  const amount = (n) => value(n, unit);
  const stats =
    r.taxShare != null
      ? [
          ["Отчисления", rate(r.taxShare)],
          ["В резерв", amount(r.transferred)],
          ["На расчётном счёте", amount(r.available)],
          ["Доход", r.income == null ? "Нет ставки" : amount(r.income)],
        ]
      : [
          ["Доход", r.income == null ? "Нет ставки" : amount(r.income)],
          ["Ставка годовых", effectiveRate(r)],
          [
            r.forfeited?.length || r.incomeIssue
              ? "Срок, дней"
              : "Дни начисления",
            r.days,
          ],
          [
            r.proceeds != null ? "Сумма с доходом" : "Остаток",
            amount(r.proceeds ?? r.closing),
          ],
        ];
  return (
    <div className="plStatement">
      <div className="plStats">
        {stats.map(([key, v]) => (
          <div key={key}>
            <span>{key}</span>
            <strong>{v}</strong>
          </div>
        ))}
      </div>
      {r.incomeIssue && <p className="plWarn">{r.incomeIssue}</p>}
      {r.forfeited?.map((x) => (
        <p key={x.start} className="plWarn">
          {x.closingMonth
            ? "За весь месяц закрытия счёта проценты не начисляются. Из расчёта исключён период " +
              range(x.start, x.end) +
              "."
            : "За неполный период " +
              range(x.start, x.end) +
              " при закрытии проценты не выплачиваются."}
        </p>
      ))}
      {r.taxShare != null && (
        <>
          <p>
            На счёте резерва · <b>{amount(r.closing)}</b>.{" "}
            {r.canRelease
              ? "Можно вернуть средства на свой счёт."
              : "Вывод средств ограничен."}{" "}
            {r.income == null && !r.incomeIssue
              ? "Для расчёта дохода нет ставки."
              : ""}
          </p>
          {+r.unfunded > 0 && (
            <p className="plWarn">
              Пропущено отчислений из-за нехватки средств · {amount(r.unfunded)}
            </p>
          )}
          {r.pending.map((x) => (
            <p key={x.day}>
              Следующее отчисление · {day(x.day)} · {amount(x.amount)}
            </p>
          ))}
          {r.credits.map((x) => (
            <p key={x.day}>
              Ожидаются проценты до {day(x.day)} · {amount(x.amount)}
            </p>
          ))}
        </>
      )}
      {r.nominalEnd && (
        <p>
          Размещение · {day(r.placed)}
          {r.window && " · " + r.window.start + "–" + r.window.end + " МСК"}.
          Возврат · <b>{day(r.returned)}</b>
          {r.shifted && " вместо " + day(r.nominalEnd)}.{" "}
          {r.interpolated &&
            "Ставка рассчитана линейно между соседними сроками."}{" "}
          {r.early && "Досрочный сценарий."}
        </p>
      )}
      {r.introEnd && <p>Акция действует по {day(r.introEnd)} включительно.</p>}
      {r.periods.length > 0 && (
        <details open={r.periods.length <= 6}>
          <summary>Расчёт процентов · {r.periods.length}</summary>
          <Table
            headers={[
              "Период",
              "Дни",
              "База",
              "Годовых",
              "Начислено",
              "За период",
            ]}
            rows={r.periods.map((x) => [
              range(x.start, x.end) + (x.promo ? " · акция" : ""),
              x.days + " / " + x.yearDays,
              amount(x.base),
              rate(x.rate),
              value(x.accrued, unit),
              amount(x.paid),
            ])}
          />
          <small>
            Выплата округляется до копеек за весь платёжный период. Отдельные
            строки показаны с округлением.
          </small>
        </details>
      )}
      {r.ledger?.length > 0 && (
        <details open={r.taxShare != null && r.ledger.length <= 6}>
          <summary>Движение средств · {r.ledger.length}</summary>
          <Table
            headers={[
              "Дата",
              "На начало",
              "Поступило",
              "Расход",
              ...(r.taxShare == null
                ? []
                : [
                    "Исключено",
                    "В резерв",
                    "Из резерва",
                    "Пропущено",
                    "Доступно",
                  ]),
              "Проценты",
              "На конец",
            ]}
            rows={r.ledger.map((x) => [
              day(x.day),
              amount(x.opening),
              amount(x.receipts),
              amount(x.spent),
              ...(r.taxShare == null
                ? []
                : [
                    x.excluded,
                    x.transfer,
                    x.released,
                    x.skipped,
                    x.available,
                  ].map(amount)),
              amount(+x.credited > 0 ? x.credited : x.paid),
              amount(x.closing),
            ])}
          />
          {r.taxShare != null && (
            <small>
              Остатки на начало и конец относятся к резерву. В колонке
              «Доступно» показан расчётный счёт.
            </small>
          )}
        </details>
      )}
    </div>
  );
}

function DepositGrid({ grid, selection }) {
  const { headers, rows } = grid;
  const n = selection?.row;
  const selected = rows[n];
  return (
    <div className="plGrid">
      {selection?.note && <p>{selection.note}</p>}
      {selected && selection.adjacent && (
        <ul>
          {selection.adjacent.map((j) => (
            <li key={j}>
              {headers[j]} ₽ · {rate(selected.values[j])}
            </li>
          ))}
        </ul>
      )}
      {selected && selection.annual != null && (
        <p>
          Для выбранной суммы и срока банк указывает{" "}
          <b>{rate(selection.annual)} годовых</b>. Диапазон ·{" "}
          {headers[selection.column]} ₽, срок · {selected.start}–{selected.end}{" "}
          дн.
        </p>
      )}
      <details>
        <summary>
          Ставки по суммам и срокам · {headers.length * rows.length}
        </summary>
        <Table
          headers={["Срок в днях", ...headers.map((x) => x + " ₽")]}
          rows={rows.map((r, i) => [
            i === n ? (
              <b>
                {r.start}–{r.end}
              </b>
            ) : (
              r.start + "–" + r.end
            ),
            ...r.values.map((v, j) =>
              i === n &&
              (j === selection.column || selection.adjacent?.includes(j)) ? (
                <mark>{rate(v)}</mark>
              ) : (
                rate(v)
              ),
            ),
          ])}
        />
      </details>
    </div>
  );
}

function SubmissionTimes({ groups }) {
  const [search, setSearch] = useState("");
  const simplify = (s) =>
    s
      .toLocaleLowerCase("ru-RU")
      .replaceAll("ё", "е")
      .replace(/[-–—‑\s]+/g, " ")
      .trim();
  const query = simplify(search);
  const all = groups
    .flatMap((g) =>
      g.cities.map((city) => ({ city, paper: g.paper, digital: g.digital })),
    )
    .sort((a, b) => a.city.localeCompare(b.city, "ru"));
  const hits = all.filter((x) => simplify(x.city).includes(query));
  return (
    <details className="plGrid plSubmission">
      <summary>Сроки подачи заявки по городам · {all.length}</summary>
      <p>
        Время местное. Банк указывает его для исполнения заявки текущим
        банковским днём. Уточните в банке график праздничных дней и доступность
        услуги.
      </p>
      <label>
        Город
        <input
          type="search"
          aria-label="Город подачи заявки"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Например, Омск"
        />
      </label>
      <div role="status" className="savMeta">
        {hits.length
          ? "Найдено городов · " + hits.length
          : "В таблице банка такого города нет. Срок уточните у банка."}
      </div>
      {hits.length > 0 && (
        <div key={query} className="plScroll" tabIndex={0}>
          <table className="plTable" aria-label="Время подачи заявки в городе">
            <thead>
              <tr>
                <th scope="col">Город</th>
                <th scope="col">На бумаге</th>
                <th scope="col">Банк-Клиент</th>
              </tr>
            </thead>
            <tbody>
              {hits.map((row) => (
                <tr key={row.city}>
                  <th scope="row">{row.city}</th>
                  <td>{row.paper}</td>
                  <td>{row.digital}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}

function TermSchedule({ rows, selection }) {
  const index = selection?.row;
  const selected = rows[index];
  const days = (r) =>
    r.start === r.end ? "1 день" : r.start + "–" + r.end + " дн.";
  return (
    <section className="plGrid plBalanceSheets plTermSchedule">
      {selected && (
        <>
          <p>Ставки на сайте, % годовых · {days(selected)}</p>
          <div className="plBaseRates">
            <span>
              Универсальный <b>{selected.standard}</b>
            </span>
            {selected.flexible && (
              <span>
                Универсальный+ <b>{selected.flexible}</b>
              </span>
            )}
          </div>
        </>
      )}
      {selection?.note && <p>{selection.note}</p>}
      <details>
        <summary>Все сроки и годовые ставки</summary>
        <Table
          stacked
          headers={["Срок", "Универсальный", "Универсальный+"]}
          rows={rows.map((r, i) => [
            i === index ? <b>{days(r)}</b> : days(r),
            ...[r.standard, r.flexible].map((v) =>
              v == null ? "Нет ставки" : i === index ? <mark>{v}</mark> : v,
            ),
          ])}
        />
      </details>
    </section>
  );
}

function publishedRate(v) {
  return v == null ? "Без процентов" : rate(v);
}

function BalanceSheets({ sheets, selection, archived = false }) {
  const active = sheets[0];
  const chosen = active.rows[selection?.row];
  const announced = sheets[1]?.rows[selection?.row];
  return (
    <div className="plGrid plBalanceSheets">
      {selection?.note && <p>{selection.note}</p>}
      {chosen && (
        <p>
          Остаток {chosen.band}. По действующей шкале при открытии сегодня
          <span className="plBaseRates">
            <span>
              Первые 60 дней <b>{publishedRate(selection.opening)}</b>
            </span>
            <span>
              С 61-го дня <b>{publishedRate(selection.later)}</b>
            </span>
          </span>
        </p>
      )}
      {!archived && sheets.length > 1 && (
        <p>
          С {day(sheets[1].effective)} банк меняет шкалу.
          {announced && (
            <>
              {" "}
              Ставки в первые 60 дней по новой редакции
              <span className="plBaseRates">
                <span>
                  Открытие сегодня{" "}
                  <b>{publishedRate(announced.first.at(-2))}</b>
                </span>
                <span>
                  Открытие {day(sheets[1].effective)}{" "}
                  <b>{publishedRate(announced.first.at(-1))}</b>
                </span>
              </span>
            </>
          )}
        </p>
      )}
      {sheets.map(({ effective, cohorts, rows }, i) => (
        <details key={effective}>
          <summary>
            {archived ? "Редакция" : i === 0 ? "Действует" : "Вступит в силу"} с{" "}
            {day(effective)} · ставки по датам открытия
          </summary>
          <p className="savMeta">
            Годовые ставки по дате открытия. С 61-го дня действует единая шкала
            для всех дат.
          </p>
          <Table
            stacked
            headers={[
              "Остаток",
              ...cohorts.map(
                (c) => "Дни 1–60 · " + c.replace(/^открытого /, ""),
              ),
              "С 61-го дня",
            ]}
            rows={rows.map((row, j) => [
              j === selection?.row ? <b>{row.band}</b> : row.band,
              ...row.first.map((v, k) =>
                i === 0 && j === selection?.row && k === cohorts.length - 1 ? (
                  <mark>{publishedRate(v)}</mark>
                ) : (
                  publishedRate(v)
                ),
              ),
              i === 0 && j === selection?.row ? (
                <mark>{publishedRate(row.later)}</mark>
              ) : (
                publishedRate(row.later)
              ),
            ])}
          />
        </details>
      ))}
    </div>
  );
}

function PackageFees({ packages, total }) {
  return (
    <div className="plGrid plBalanceSheets plPackageFees">
      <details>
        <summary>
          Комиссии и редакции · сверено {packages.length} из {total} пакетов
        </summary>
        <Table
          stacked
          headers={[
            "Пакет РКО",
            "Открытие",
            "В месяц онлайн",
            "Закрытие",
            "Сборник от",
          ]}
          rows={packages.map((p) => [
            p.name,
            p.closedSince ? (
              <b>Закрыто с {day(p.closedSince)}</b>
            ) : (
              p.opening + " ₽"
            ),
            p.monthlyOnline + " ₽",
            p.closing + " ₽",
            <a
              className="link"
              href={
                "/api/file/" + encodeURIComponent(p.doc) + "#page=" + p.page
              }
              target="_blank"
              rel="noreferrer"
              aria-label={
                p.name + " · " + day(p.revision) + " · страница " + p.page
              }
            >
              {day(p.revision)} · с. {p.page}
            </a>,
          ])}
        />
      </details>
    </div>
  );
}

function SupplementRules({ sheets }) {
  const reviewed = sheets.filter((sheet) => sheet.supplements);
  if (!reviewed.length) return null;
  const active = reviewed.at(-1).supplements;
  return (
    <section className="plSupplement">
      <p>
        <strong>Ограничение по ВЭД.</strong> По сноске 3 надбавка не действует в
        первые 60 дней при остатке от 10 000 ₽ и меньше 1 500 000 ₽. В пункте
        2.2.2 для этого диапазона приведена ставка с надбавкой. В расчёт она не
        входит.
      </p>
      <details>
        <summary>Надбавки, исключения и сноски</summary>
        <p>
          Тариф для малого бизнеса распространяется на юридических лиц, ИП и лиц
          с частной практикой. Годовая выручка клиента или группы за прошлый
          календарный год должна быть не выше 2 млрд ₽ или эквивалента в другой
          валюте.
        </p>
        <h4>Новые клиенты</h4>
        <p>
          Размер зависит от даты открытия. Надбавка действует только в первые 60
          календарных дней при фактическом остатке от 10 000 ₽ включительно до 1
          500 000 ₽, не включая верхнюю границу.
        </p>
        <dl className="plBonusRates" aria-label="Надбавка по дате открытия">
          {active.newClient.map((row) => (
            <React.Fragment key={row.opening}>
              <dt>{row.opening}</dt>
              <dd>+{rate(row.points)}</dd>
            </React.Fragment>
          ))}
        </dl>
        <p className="savMeta">
          По редакции с {day(reviewed.at(-1).effective)}. В пункте 2.3.1 банк
          указывает надбавки в процентах годовых.
        </p>
        <p>Нужно выполнить одно из условий.</p>
        <ul>
          <li>
            До 21.09.2026 у клиента не было расчётных счетов в банке. Он открыл
            первый накопительный счёт в течение 30 календарных дней с даты
            открытия первого расчётного счёта.
          </li>
          <li>
            В третьем квартале 2026 года по рублёвым расчётным счетам в банке не
            было поступлений. Надбавка относится к первому накопительному счёту,
            открытому с 30.10.2026 по 31.12.2026 включительно.
          </li>
        </ul>
        <h4>Внешнеэкономическая деятельность · +{rate(active.trade)}</h4>
        <p>
          Банк учитывает постановку на учёт или перевод в ПСБ внешнеторгового
          контракта или кредитного договора с 01.07.2026. Уполномоченное лицо
          должно отправить запрос через PSB On-Line так, чтобы банк получил его
          до конца последнего рабочего дня этого месяца. Одновременно нужны
          права первой подписи, второй подписи и исполнителя.
        </p>
        <p>
          Надбавка применяется к самому раннему накопительному счёту с первого
          дня следующего месяца до конца месяца снятия контракта с учёта или
          перевода в другой банк. Действует ограничение из сноски 3.
        </p>
        <p>
          Обе надбавки могут действовать на одном счёте. На время начисления
          процентов по отдельному соглашению ни одна из них не действует. Радар
          не суммирует их с базовой ставкой.
        </p>
        <details>
          <summary>Проверить условия в документах · {reviewed.length}</summary>
          <BalanceSources
            proof={reviewed.flatMap((sheet) => sheet.supplements.proof)}
          />
        </details>
      </details>
    </section>
  );
}

// In some bank PDFs the Symbol font encodes a list dash as U+F02D.
function readableQuote(text) {
  return text?.replaceAll("\uf02d", "–");
}

function BalanceSources({ proof }) {
  const documents = new Map();
  for (const item of proof) {
    if (!documents.has(item.id)) documents.set(item.id, []);
    documents.get(item.id).push(item);
  }
  return Array.from(documents.values()).map((items) => (
    <section key={items[0].id} className="plBalanceSource">
      <Proof p={items[0]} excerpt={false} />
      <dl>
        {items.map((p, i) => (
          <React.Fragment key={p.loc + "-" + i}>
            <dt>
              {p.kind === "book" &&
              /^[a-f0-9]{32}$/u.test(p.id) &&
              /^Стр\. \d+$/u.test(p.loc) ? (
                <External href={fileTarget(p.id, p.loc)}>
                  {p.heading || p.loc}
                </External>
              ) : (
                p.heading || p.loc
              )}
            </dt>
            <dd className={p.kind === "page" ? "plWebQuote" : undefined}>
              {readableQuote(p.quote)}
            </dd>
          </React.Fragment>
        ))}
      </dl>
    </section>
  ));
}

export function PublicTerms({ notice, compact = false }) {
  return (
    <article className="plNotice">
      <div className="plNoticeHead">
        {!compact && (
          <span className="savBank">
            <Logo bank={notice.bank} />
            {notice.bankName}
          </span>
        )}
        <strong>{notice.title}</strong>
      </div>
      <p>{notice.summary}</p>
      {notice.editionNote && <p className="plCampaign">{notice.editionNote}</p>}
      {!!notice.bankPlans?.length && (
        <p className="savMeta">Пакеты · {notice.bankPlans.join(", ")}</p>
      )}
      {!!notice.termBands?.length && <TermOptions notice={notice} />}
      {notice.conditions?.length > 0 && (
        <details className="plConditions">
          <summary>Как работает размещение</summary>
          <dl>
            {notice.conditions.map(({ heading, text }) => (
              <div key={heading}>
                <dt>{heading}</dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
      {notice.eligibility && <p className="plCampaign">{notice.eligibility}</p>}
      {notice.submissionNote && (
        <p className="plCampaign">{notice.submissionNote}</p>
      )}
      {notice.submissionTimes && (
        <SubmissionTimes groups={notice.submissionTimes} />
      )}
      {notice.termTable && (
        <TermSchedule
          rows={notice.termTable}
          selection={notice.termSelection}
        />
      )}
      {notice.grid && (
        <DepositGrid grid={notice.grid} selection={notice.selection} />
      )}
      {notice.packages && (
        <PackageFees packages={notice.packages} total={notice.packageCount} />
      )}
      {notice.balanceSheets && (
        <BalanceSheets
          sheets={notice.balanceSheets}
          selection={notice.balanceSelection}
        />
      )}
      {notice.balanceSheets && (
        <SupplementRules sheets={notice.balanceSheets} />
      )}
      <p className="savMeta">{notice.action}</p>
      {notice.campaign && <p className="plCampaign">{notice.campaign}</p>}
      <details>
        <summary>
          Что написано у банка · {date(notice.observed, true)} МСК
        </summary>
        {notice.balanceSheets || notice.packages || notice.proof.length > 3 ? (
          <BalanceSources proof={notice.proof} />
        ) : (
          notice.proof.map((e, i) => <Proof key={e.id + i} p={e} />)
        )}
      </details>
    </article>
  );
}

export function ArchivedTerms({ archive }) {
  return (
    <details className="plArchive">
      <summary>
        <span>
          {archive.bankName && <Logo bank={archive.bank} />}
          {archive.bankName} · {archive.title}
        </span>
        <span>Архив · проверка {date(archive.checkedAt, true)} МСК</span>
      </summary>
      <div className="plNotice">
        <p>
          <strong>Актуальность не подтверждена.</strong> {archive.reason}{" "}
          Последняя попытка {date(archive.failedAt, true)} МСК.
        </p>
        <p>
          Здесь сохранены базовые ставки из предыдущей проверки. Они не
          участвуют в расчёте дохода, рейтинге и уведомлениях о ставках.
        </p>
        <BalanceSheets archived sheets={archive.balanceSheets} />
        <SupplementRules sheets={archive.balanceSheets} />
        <details>
          <summary>Сохранённые документы и фрагменты</summary>
          <BalanceSources proof={archive.proof} />
        </details>
      </div>
    </details>
  );
}

function BalanceDifference({ row, unit }) {
  const sources = row.offer.balanceDifference;
  if (!sources?.length) return null;
  const effect = row.balanceEffect;
  return (
    <section className="plBalanceDiff" aria-label="Расхождение в условиях">
      <strong>Какой остаток берёт банк</strong>
      <p>
        Радар использует входящий остаток по условиям вклада. На странице
        сервиса банк указывает минимальный остаток за день.
      </p>
      {effect && (
        <p>
          По документу доход составит <b>{value(effect.opening, unit)}</b>.
          {+effect.difference === 0 ? (
            " В этом сценарии оба способа дают одинаковый доход."
          ) : (
            <>
              {" "}
              Если изменить только способ определения остатка, получится{" "}
              <b>{value(effect.dailyMinimum, unit)}</b>. Разница за период ·{" "}
              <b>{value(effect.difference, unit)}</b>.
            </>
          )}
        </p>
      )}
      <details>
        <summary>Сопоставить две формулировки</summary>
        {sources.map((p) => (
          <Proof key={p.id} p={p} />
        ))}
      </details>
    </section>
  );
}

function Proof({ p, excerpt = true }) {
  const { show } = useApp();
  const book = p.kind === "book";
  return (
    <div className="plProof">
      <div>
        <button
          className="link"
          onClick={() => show({ type: book ? "doc" : "official", id: p.id })}
        >
          <FileText size={15} />
          {p.title}
        </button>
        <span className="savMeta">
          {p.loc} · {date(p.last, true) + "\u00a0МСК"} · {p.hash.slice(0, 10)}
        </span>
      </div>
      {excerpt && <blockquote>{readableQuote(p.quote)}</blockquote>}
      <div>
        <External href={p.url}>Сайт банка</External>
        {book && (
          <a
            href={
              "/api/file/" +
              encodeURIComponent(p.id) +
              "#page=" +
              (p.loc.match(/\d+/)?.[0] || 1)
            }
            target="_blank"
            rel="noreferrer"
          >
            Сохранённый документ <ArrowUpRight size={15} />
          </a>
        )}
      </div>
    </div>
  );
}

function History({ rows, unit, observations }) {
  const { show } = useApp();
  const graph = rows.length > 1 && rows.every((x) => x.rate != null);
  const values = rows.map((x) => Number(x.rate));
  const yMin = Math.min(...values),
    yMax = Math.max(...values);
  const start = Date.parse(rows[0]?.on),
    end = Date.parse(rows.at(-1)?.on);
  const xy = rows.map((x, i) => [
    55 + ((Date.parse(x.on) - start) / Math.max(1, end - start)) * 445,
    88 - ((values[i] - yMin) / (yMax - yMin || 1)) * 62,
  ]);
  return (
    <div className="plHistory">
      <h3>История условий</h3>
      <p className="savMeta">
        Меняем только редакцию условий. Сумма, даты размещения и операции
        одинаковы во всех строках.
      </p>
      {graph && (
        <svg
          role="img"
          aria-label={
            "Ставки по редакциям. " +
            rows.map((x) => day(x.on) + " · " + rate(x.rate)).join(", ")
          }
          viewBox="0 0 556 126"
        >
          {[26, 57, 88].map((y) => (
            <path
              key={y}
              d={"M10 " + y + "H546"}
              stroke="#e7ebf1"
              fill="none"
            />
          ))}
          {xy.map(([x, y], i) => (
            <g key={rows[i].on}>
              {i > 0 && (
                <path
                  d={"M" + xy[i - 1].join(" ") + "H" + x + "V" + y}
                  stroke="#285cc4"
                  strokeWidth="2.2"
                  strokeDasharray={rows[i].future ? "5 4" : undefined}
                  fill="none"
                />
              )}
              <circle
                cx={x}
                cy={y}
                r="4"
                fill={rows[i].future ? "white" : "#285cc4"}
                stroke="#285cc4"
                strokeWidth="2"
              />
              {(i === 0 ||
                i === xy.length - 1 ||
                (x - xy[i - 1][0] > 85 && xy[i + 1][0] - x > 85)) && (
                <>
                  <text
                    x={x}
                    y={y - 11}
                    textAnchor="middle"
                    fill="#234e9c"
                    stroke="white"
                    strokeWidth={4}
                    strokeLinejoin="round"
                    paintOrder="stroke"
                  >
                    {rate(rows[i].rate)}
                  </text>
                  <text x={x} y="115" textAnchor="middle" fill="#606b80">
                    {day(rows[i].on)}
                  </text>
                </>
              )}
            </g>
          ))}
        </svg>
      )}
      {rows.length === 0 ? (
        <p>
          В источнике нет даты начала действия. Дату загрузки не используем как
          дату тарифа.
        </p>
      ) : (
        <>
          {rows.length === 1 && (
            <p>
              Сохранена одна датированная редакция. Для динамики нужна
              следующая.
            </p>
          )}
          <Table
            headers={["Условия с", "Годовых", "Доход", "Основание"]}
            rows={rows.map((x) => [
              day(x.on) + (x.future ? " · план" : ""),
              rate(x.rate),
              x.reason || value(x.income, unit),
              <External key={x.on} href={x.source.url}>
                {x.source.loc + " · " + x.source.hash.slice(0, 8)}
              </External>,
            ])}
          />
        </>
      )}
      <h3>Наблюдения за источниками</h3>
      <p className="savMeta">
        Сохраняем каждую редакцию один раз. Повторная загрузка того же файла
        обновляет время наблюдения.
      </p>
      <Table
        headers={[
          "Редакция",
          "Впервые получена, МСК",
          "Последняя загрузка, МСК",
          "Состояние",
        ]}
        rows={observations.map((x) => [
          <button
            className="link"
            key={x.id}
            onClick={() =>
              show({ type: x.kind === "page" ? "official" : "doc", id: x.id })
            }
          >
            {x.kind === "page" ? "Сайт" : "Документ"} · {x.hash.slice(0, 10)}
          </button>,
          date(x.first, true),
          date(x.last, true),
          x.active ? "Сохранена" : "В архиве",
        ])}
      />
    </div>
  );
}

function Variation({ v, unit }) {
  if (!v) return null;
  const delta = (n) => (n == null ? "—" : (+n > 0 ? "+" : "") + value(n, unit));
  return (
    <div className="plVariant">
      <h3>{v.title}</h3>
      {v.reason ? (
        <p>{v.reason}</p>
      ) : (
        <>
          <p>
            {v.reserveDelta != null ? (
              <>
                Изменение резерва · <b>{delta(v.reserveDelta)}</b>. Изменение
                доступной суммы · <b>{delta(v.availableDelta)}</b>.
              </>
            ) : (
              <>
                Доход · <b>{value(v.income, unit)}</b>. Дата возврата ·{" "}
                {day(v.returned)}.
              </>
            )}
            {v.incomeDelta != null && (
              <>
                {" "}
                Разница в доходе · <b>{delta(v.incomeDelta)}</b>.
              </>
            )}
          </p>
          <small>
            Меняем один параметр. Все остальные вводные и редакция условий
            остаются прежними.
          </small>
        </>
      )}
    </div>
  );
}

function Evidence({ row, unit }) {
  const { offer: o, result: r, insight } = row;
  const [tab, set] = useState("analysis");
  const rules = o.rules;
  const tabs = {
    analysis: "Вывод",
    calc: "Расчёт",
    history: "История",
    proof: "Источники",
  };
  return (
    <section className="card plDetail">
      <div className="plHead">
        <h2>
          <Logo bank={o.bank} />
          {row.bankName} · {o.title}
        </h2>
        <span className="savMeta">
          {o.transferFrom || o.rateSeen
            ? [
                o.transferFrom && "Отчисления с " + day(o.transferFrom),
                o.rateSeen && "Шкала впервые замечена " + day(o.rateSeen),
              ]
                .filter(Boolean)
                .join(" · ")
            : o.validFrom
              ? "С " +
                day(o.validFrom) +
                (o.validTo ? " по " + day(o.validTo) : "")
              : o.editionAsOf
                ? "Редакция на " +
                  day(o.editionAsOf) +
                  (o.validTo ? " · по " + day(o.validTo) : "")
                : o.estimateFrom
                  ? "Данные для оценки с " +
                    day(o.estimateFrom) +
                    " · начало действия не указано"
                  : "Без даты вступления"}
        </span>
      </div>
      <div className="plLocalTabs">
        {Object.entries(tabs).map(([key, label]) => (
          <button key={key} aria-pressed={tab === key} onClick={() => set(key)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "analysis" && (
        <>
          <p className="plThesis">{insight.summary}</p>
          <BalanceDifference row={row} unit={unit} />
          {!r.sourceIssue && (
            <>
              <p>{o.description}</p>
              <p className="savMeta">{o.caution}</p>
            </>
          )}
          {insight.changes?.map((x) => (
            <p key={x.after}>
              С {day(x.after)} разница в доходе по той же операции ·{" "}
              <b>
                {+x.difference > 0 ? "+" : ""}
                {value(x.difference, unit)}
              </b>
            </p>
          ))}
          <Variation v={row.alternative} unit={unit} />
          <div className="plNext">
            <h3>Что проверить</h3>
            <p>{insight.action}</p>
          </div>
          <Proof p={o.proof[0]} excerpt={false} />
        </>
      )}
      {tab === "calc" && (
        <>
          {!o.comparable && o.reason !== r.reason && (
            <p className="plWarn">{o.reason}</p>
          )}
          <Statement r={r} unit={unit} />
          <BalanceDifference row={row} unit={unit} />
          {!r.sourceIssue && rules.base && (
            <>
              <h3>
                {methods[rules.method]} ·{" "}
                {rules.base.progressive
                  ? "по частям суммы"
                  : "единая ставка на остаток"}
              </h3>
              {rules.forfeit_closing_month && (
                <p className="savMeta">
                  Последний день сценария считается датой закрытия счёта. Пакет
                  выбирают по договору на дату открытия.
                </p>
              )}
              {rules.method === "opening" &&
                rules.uncertain_bounds?.length > 0 && (
                  <p className="plWarn">
                    В справочнике нет ставки для точной суммы{" "}
                    {rules.uncertain_bounds
                      .map((x) => value(x, unit))
                      .join(", ")}
                    . Следующая ставка применяется строго выше этой суммы.
                  </p>
                )}
              {rules.base.above != null && (
                <p className="savMeta">
                  Шкала действует для остатков строго больше{" "}
                  {value(rules.base.above, unit)}. Верхние границы включены.
                </p>
              )}
              <Table
                headers={["Верхняя граница", "Ставка годовых"]}
                rows={rules.base.tiers.map((x) => [
                  x.until == null ? "Без ограничения" : value(x.until, unit),
                  rate(x.rate),
                ])}
              />
            </>
          )}
          {!r.sourceIssue && rules.windows.length > 0 && (
            <Table
              headers={["Регистрация в ДБО, МСК", "Ставка годовых"]}
              rows={rules.windows.map((w) => [
                w.start + " – " + w.end,
                rate(w.rate),
              ])}
            />
          )}
          {!r.sourceIssue && rules.terms.length > 0 && (
            <Table
              headers={["Срок", "Ставка годовых"]}
              rows={rules.terms.map((t) => [
                (t.from_days ? t.from_days + "–" : "") + t.days + " дн.",
                rate(t.rate),
              ])}
            />
          )}
        </>
      )}
      {tab === "history" && (
        <History
          rows={row.history}
          unit={unit}
          observations={row.observations}
        />
      )}
      {tab === "proof" && (
        <>
          <p>{o.reason}</p>
          {r.sourceIssue && o.status !== "conflict" && (
            <>
              <h3>Сохранённое описание</h3>
              <p>{o.description}</p>
              <p className="savMeta">{o.caution}</p>
            </>
          )}
          {o.proof.map((p, i) => (
            <Proof p={p} key={p.id + i} />
          ))}
        </>
      )}
    </section>
  );
}

const reasons = {
  verified: "По документу",
  estimate: "Оценка",
  stale: "Устарело",
  waiting: "Сохранённая версия",
  archive: "Архив",
  conflict: "Расхождение",
  undated: "Без даты",
  failed: "Сбой проверки",
  example: "Пример банка",
};

function Result({ result, data }) {
  const { show } = useApp();
  const [chosen, choose] = useState("");
  const [preferences, setPreferences] = useState({});
  // Only group preliminary variants. Never hide an offer included in the ranking.
  const groups = new Map();
  for (const { offer } of result.rows) {
    const v = offer.variant;
    if (offer.comparable || !v?.group || !v.label) continue;
    if (!groups.has(v.group)) groups.set(v.group, new Set());
    groups.get(v.group).add(v.label);
  }
  const selectedVariant = (group) =>
    groups.get(group).has(preferences[group])
      ? preferences[group]
      : groups.get(group).values().next().value;
  const rows = result.rows.filter(
    ({ offer: o }) =>
      o.comparable ||
      !o.variant?.group ||
      !o.variant.label ||
      selectedVariant(o.variant.group) === o.variant.label,
  );
  const row = rows.find((x) => x.offer.id === chosen) || rows[0];
  function pickVariant(group, label) {
    setPreferences((prev) => ({ ...prev, [group]: label }));
    const current = row?.offer.variant?.packages?.[0];
    const options = result.rows.filter(
      ({ offer: o }) => o.variant?.group === group && o.variant.label === label,
    );
    const match =
      options.find(({ offer: o }) => o.variant.packages.includes(current)) ||
      options[0];
    if (match) choose(match.offer.id);
  }
  const { currency, product } = result.scenario;
  const tax = product === "tax",
    unit = units[currency];
  return (
    <>
      <section className="card plResult" aria-label="Результаты сравнения">
        <div className="plHead">
          <h2>Условия банков</h2>
          <span className="savMeta">{date(result.asOf, true)} МСК</span>
        </div>
        <p className="savMeta">
          Сопоставимы на сегодня · {result.compared} из {result.banks}.{" "}
          {result.groups.some((x) => x.banks > 1)
            ? "Рейтинг по доходу среди банков с одной датой возврата."
            : "Для рейтинга нужны два банка с одинаковой датой возврата."}
        </p>
        {Array.from(groups, ([group, labels]) => (
          <label className="plVariant" key={group}>
            <span>
              {group} · {labels.size} вариантов
            </span>
            <span className="plVariantChoice">
              <span aria-hidden="true">{selectedVariant(group)}</span>
              <select
                aria-label={"Условия · " + group}
                value={selectedVariant(group)}
                onChange={(e) => pickVariant(group, e.target.value)}
              >
                {Array.from(labels, (label) => (
                  <option key={label} value={label}>
                    {label}
                  </option>
                ))}
              </select>
            </span>
          </label>
        ))}
        {result.rows.length === 0 ? (
          <p className="plWarn">
            На эту дату нет разобранных предложений. Можно проверить ссылки по
            банкам и добавить свой расчёт.
          </p>
        ) : (
          <>
            <div
              className="plOffers"
              role="group"
              aria-label="Выбор предложения"
            >
              <div className="plOfferHeader">
                <span>Банк и продукт</span>
                <span>Годовых</span>
                <span>{tax ? "В резерв" : "Доход"}</span>
                <span>{tax ? "Доступно" : "Возврат"}</span>
                <span>Основание</span>
                <span />
              </div>
              {rows.map((x) => {
                const r = x.result,
                  o = x.offer;
                return (
                  <button
                    className="plOffer"
                    aria-pressed={row === x}
                    key={o.id}
                    onClick={() => choose(o.id)}
                  >
                    <span className="plIdentity">
                      <Logo bank={o.bank} />
                      <span>
                        <b>
                          {x.rank && x.rank + ". "}
                          {x.bankName}
                        </b>
                        <small>{o.title}</small>
                        {!r.sourceIssue && o.variant?.deadline && (
                          <small>
                            До {o.variant.deadline} МСК · от{" "}
                            {value(o.rules.minimum, unit)}
                          </small>
                        )}
                      </span>
                    </span>
                    <span data-caption="Годовых">
                      {!r.availableForPlacement &&
                      !r.sourceIssue &&
                      o.variant?.deadline &&
                      o.rules.windows.length === 1 ? (
                        <>
                          {rate(o.rules.windows[0].rate)}
                          <small>По документу</small>
                        </>
                      ) : (
                        effectiveRate(r)
                      )}
                    </span>
                    <span data-caption={tax ? "В резерв" : "Доход"}>
                      {value(tax ? r.transferred : r.income, unit)}
                    </span>
                    <span data-caption={tax ? "Доступно" : "Возврат"}>
                      {tax ? value(r.available, unit) : day(r.returned)}
                    </span>
                    <span className={o.comparable ? "plGood" : "plNote"}>
                      {o.comparable ? (
                        <>
                          <Check size={14} />
                          Сопоставимо
                        </>
                      ) : r.sourceIssue ? (
                        reasons[o.status]
                      ) : !r.availableForPlacement ? (
                        "Недоступно"
                      ) : o.status === "verified" ? (
                        "Оценка"
                      ) : (
                        reasons[o.status]
                      )}
                    </span>
                    <ChevronDown size={16} />
                  </button>
                );
              })}
            </div>
            {result.groups
              .filter((x) => x.banks > 1)
              .map((x) => (
                <p key={x.returned}>
                  Медиана дохода к {day(x.returned)} · {value(x.median, unit)}.
                  Банков · {x.banks}.
                </p>
              ))}
          </>
        )}
        {result.notices?.length > 0 && (
          <section className="plNotices" aria-label="Ориентиры с сайтов банков">
            <h3>Ориентиры с сайтов банков</h3>
            <p className="savMeta">
              Для расчёта дохода данных пока недостаточно. В рейтинг эти условия
              не входят.
            </p>
            {result.notices.map((n) => (
              <PublicTerms key={n.bank} notice={n} />
            ))}
          </section>
        )}
        {result.archivedNotices?.length > 0 && (
          <section className="plNotices" aria-label="Архив условий">
            <h3>Сохранённые условия</h3>
            <p className="savMeta">
              Последняя проверка завершилась ошибкой. Откройте архив, чтобы
              сверить прежние документы.
            </p>
            {result.archivedNotices.map((archive) => (
              <ArchivedTerms key={archive.bank} archive={archive} />
            ))}
          </section>
        )}
        {result.gaps.length > 0 && (
          <details className="plGaps">
            <summary>
              Не хватает данных для расчёта · {result.gaps.length}
            </summary>
            {result.gaps.map((g) => (
              <button
                key={g.bank}
                onClick={() =>
                  show({
                    type: "coverage",
                    id: g.bank + "-" + product,
                    row: data.items.find(
                      (x) => x.bank === g.bank && x.product === product,
                    ),
                  })
                }
              >
                <span>
                  <Logo bank={g.bank} />
                  {g.name}
                </span>
                <small>{g.reason}</small>
                <ArrowRight size={15} />
              </button>
            ))}
          </details>
        )}
      </section>
      {row && <Evidence row={row} unit={unit} key={row.offer.id} />}
      {result.hypothesis && (
        <section className="card plOwn">
          <h2>Свой расчёт</h2>
          <p className="savMeta">
            Используются введённые вручную условия. Расчёт исключён из рейтинга.
          </p>
          <Statement r={result.hypothesis} unit={unit} />
        </section>
      )}
      {result.calendar.length > 0 && (
        <p className="savMeta plCalendar">
          Рабочие дни по пятидневной неделе в России. Даты могут отличаться в
          конкретном банке. Переносы выходных{" "}
          {result.calendar.map((x) => (
            <External key={x.year} href={x.url}>
              {x.reference}
            </External>
          ))}
        </p>
      )}
    </>
  );
}

export function PlacementDesk({ data, product, bank }) {
  const seed = () => initial(product, data.asOf.slice(0, 10), bank);
  const [form, set] = useState(seed);
  const [request, run] = useState(() => ({ payload: requestOf(form) }));
  const [error, fail] = useState("");
  const [changed, dirty] = useState(false);
  const [answer, save] = useState(null);
  const [pending, wait] = useState(true);
  const anchor = useRef(null);
  useEffect(() => {
    let live = true;
    wait(true);
    api("placements/compare", request.payload)
      .then((result) => {
        if (live) {
          save(result);
          wait(false);
          if (request.scroll)
            requestAnimationFrame(() =>
              anchor.current?.scrollIntoView({ block: "start" }),
            );
        }
      })
      .catch((e) => {
        if (live) {
          fail(e.message);
          wait(false);
        }
      });
    return () => {
      live = false;
    };
  }, [request]);
  function change(patch) {
    set((prev) => ({ ...prev, ...patch }));
    dirty(true);
    fail("");
  }
  function start(v, scroll) {
    try {
      const payload = requestOf(v);
      fail("");
      save(null);
      dirty(false);
      wait(true);
      run({ payload, scroll });
    } catch (e) {
      fail(e.message);
    }
  }
  return (
    <div className="plDesk">
      <ScenarioForm
        data={data}
        form={form}
        change={change}
        loading={pending}
        reset={() => {
          const v = seed();
          set(v);
          start(v, false);
        }}
        submit={(e) => {
          e.preventDefault();
          start(form, true);
        }}
      />
      <div className="plAnchor" ref={anchor} />
      {error ? (
        <p role="alert" className="plWarn">
          {error}
        </p>
      ) : changed ? (
        <p className="plRecalc" role="status">
          Параметры изменились. Нажмите «Сравнить условия», чтобы пересчитать
          результат.
        </p>
      ) : pending ? (
        <p role="status" className="card">
          Проверяю редакции и рассчитываю доход…
        </p>
      ) : (
        answer && <Result result={answer} data={data} />
      )}
    </div>
  );
}
