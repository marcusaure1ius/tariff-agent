import React, { useEffect, useState } from "react";
import { Evidence, fileTarget } from "./Evidence";
import { BookChanges } from "./BookChanges";
import { PageVersions } from "./OfficialPages";
import { SourceStatus, CheckResult } from "./SourceStatus";
import { AddressSummary } from "./SourceJournal";
import { Input } from "@alfalab/core-components-input";
import { ChevronRight, RefreshCw, Plus, Check, Upload } from "lucide-react";
import {
  api,
  Btn,
  useApp,
  Logo,
  money,
  date,
  Select,
  ServiceSelect,
  Panel,
  Empty,
  External,
} from "./ui";

function BankSelect({ value, onChange, all }) {
  const { db } = useApp();
  return (
    <Select
      label="Банк"
      options={{
        ...(all ? { all: "Все банки" } : {}),
        ...Object.fromEntries(
          Object.entries(db.banks).map(([k, v]) => [k, v[0]]),
        ),
      }}
      value={value}
      onChange={onChange}
    />
  );
}
function Reference({ item, name }) {
  const r = item.reading || {};
  const stamp = (value) => date(value, true) + "\u00a0МСК";
  const written = r.updatedOn || r.publishedOn;
  const noteDate = written
    ? new Date(written + "T00:00:00+03:00")
        .toLocaleDateString("ru-RU", {
          timeZone: "Europe/Moscow",
          day: "numeric",
          month: "long",
          year: "numeric",
        })
        .replace(" г.", "")
    : null;
  const origin = noteDate
    ? (r.updatedOn ? "Обновлено банком " : "Опубликовано ") + noteDate
    : "Дата статьи не указана";
  return (
    <details className="bankReference">
      <summary>
        <span>
          {name} · {item.title}
        </span>
        <span className="referenceDate">{origin}</span>
      </summary>
      <div className="referenceLog">
        {item.observed && r.status !== "unknown" && (
          <span>Текст получен {stamp(item.observed)}</span>
        )}
        {r.attemptedAt && <span>Последняя попытка {stamp(r.attemptedAt)}</span>}
        {r.note && <strong>{r.note}</strong>}
        {r.attemptedAt && <span>Показан сохранённый текст.</span>}
        {r.deferredAt && <span>Запрос отложен {stamp(r.deferredAt)}</span>}
      </div>
      <p>{item.content}</p>
      <External href={item.url}>Открыть источник</External>
    </details>
  );
}

export function Documents() {
  const { db, show, bankName, initialBank } = useApp();
  const [bank, set] = useState(initialBank || "all");
  const refs = (db.references || []).filter(
    (r) => bank === "all" || bank === r.bank,
  );
  const items = db.docs
    .filter((d) => bank === "all" || d.bank === bank)
    .sort(
      (a, b) =>
        Number(b.active) - Number(a.active) ||
        (b.planCount ?? b.rows.filter((r) => r.plan).length) -
          (a.planCount ?? a.rows.filter((r) => r.plan).length),
    );
  return (
    <section className="card">
      <div className="spread">
        <BankSelect value={bank} onChange={set} all />
        {!db.account || db.account.admin ? (
          <Btn
            icon={Upload}
            onClick={() =>
              show({ type: "upload", bank: bank === "all" ? "alfa" : bank })
            }
          >
            Загрузить файл
          </Btn>
        ) : null}
      </div>
      {!!refs.length && (
        <details className="supplements method">
          <summary>Справочные материалы · {refs.length}</summary>
          <small>
            Краткие условия с сайтов банков. Эти данные в расчёт не входят.
          </small>
          {refs.map((r) => (
            <Reference key={r.url} item={r} name={bankName(r.bank)} />
          ))}
        </details>
      )}
      {!items.length && (
        <Empty>
          Загрузите PDF или Excel либо запустите проверку источников.
        </Empty>
      )}
      {items.map((d) => (
        <button
          key={d.id}
          className="line flex"
          onClick={() => show({ type: "doc", id: d.id })}
        >
          <Logo bank={d.bank} />
          <span className="grow">
            <b>
              {bankName(d.bank)} · {d.title}
            </b>
            <small>
              {date(d.date, true)} · {d.kind.toUpperCase()} ·{" "}
              {d.active && d.kind === "zip"
                ? d.attachments
                  ? "Для справки · прочитано " +
                    d.attachments.read +
                    " из " +
                    d.attachments.total
                  : "Справочные материалы"
                : d.active
                  ? "Подтверждено " +
                    d.rows.filter((r) => r.approved).length +
                    " из " +
                    (d.rowCount ?? d.rows.length)
                  : "Архив"}
              {d.kind === "zip"
                ? ""
                : d.changeType === "layout"
                  ? " · Содержание совпадает"
                  : d.previous
                    ? " · На перепроверке страниц или строк " +
                      (d.changeCount ?? d.changed?.length ?? 0)
                    : ""}
            </small>
          </span>
          <ChevronRight size={18} />
        </button>
      ))}
    </section>
  );
}
export function UploadPanel({ bank: initial }) {
  const { submit, go, close, busy } = useApp(),
    [bank, setBank] = useState(initial);
  return (
    <Panel title="Загрузить сборник">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const form = new FormData(e.target);
          form.set("bank", bank);
          if (await submit("upload", form)) {
            go("docs");
            close();
          }
        }}
      >
        <BankSelect value={bank} onChange={setBank} />
        <Input block name="plan" label="Пакет, если он один" maxLength={100} />
        <Select
          name="segment"
          label="Сегмент"
          options={{ "": "Сегмент не указан", ЮЛ: "ЮЛ", ИП: "ИП", Все: "Все" }}
        />
        <input name="region" placeholder="Регион или Россия" />
        <label>Действует с</label>
        <input name="start" type="date" />
        <small>
          Загружайте только публичные документы. Для разбора фрагменты могут
          передаваться в Polza.ai.
        </small>
        <input
          type="file"
          name="file"
          required
          accept=".pdf,.xlsx,.xls,.docx"
        />
        <small>
          До 25 МБ. Для загрузки новой версии используйте то же имя файла и
          банк. После загрузки проверьте сопоставление услуг.
        </small>
        <Btn type="submit" view="primary" loading={busy}>
          Загрузить
        </Btn>
      </form>
    </Panel>
  );
}
function ArchiveText({ doc }) {
  const [status, setStatus] = useState("");
  const [parts, setParts] = useState(null);
  const [query, search] = useState("");
  const [limit, more] = useState(12);
  const norm = (s) =>
    s.toLowerCase().replaceAll("ё", "е").replace(/\s+/g, " ").trim();
  const needle = norm(query);
  const visible = parts?.filter(
    ([loc, text]) => !needle || norm(loc + " " + text).includes(needle),
  );
  const summary = doc.attachments;
  async function open() {
    setStatus("Загружаю текст…");
    try {
      const pages = await api("text/" + encodeURIComponent(doc.id));
      setParts(Object.entries(pages));
      setStatus("");
    } catch {
      setStatus("Текст пока недоступен. Повторите попытку.");
    }
  }
  return (
    <section className="archiveText" aria-label="Содержимое архива">
      <h3>Справочные материалы</h3>
      {summary && (
        <p>
          Прочитано {summary.read} из {summary.total} ·{" "}
          {Object.entries(summary.formats)
            .map(([fmt, n]) => fmt + " × " + n)
            .join(", ")}
        </p>
      )}
      {summary?.total > summary?.read && (
        <p className="hint">
          Пропущено ·{" "}
          {Object.entries(summary.skipped)
            .map(([kind, n]) => kind + " × " + n)
            .join(", ")}
        </p>
      )}
      <p className="hint">
        У вложений могут отличаться сроки и условия. Для расчётов нужен
        отдельный подтверждённый сборник.
      </p>
      {!parts && (
        <button
          type="button"
          className="link"
          onClick={open}
          disabled={status === "Загружаю текст…"}
        >
          Читать текст вложений
        </button>
      )}
      <span role="status">{status}</span>
      {parts && (
        <>
          <label>
            Поиск по вложениям
            <input
              type="search"
              value={query}
              placeholder="Слово или фраза"
              onChange={(e) => {
                search(e.target.value);
                more(12);
              }}
            />
          </label>
          <small aria-live="polite">
            Найдено фрагментов · {visible.length}
          </small>
          {visible.slice(0, limit).map(([loc, text]) => (
            <details key={loc}>
              <summary>{loc}</summary>
              <pre>{text}</pre>
            </details>
          ))}
          {visible.length > limit && (
            <button
              className="link"
              type="button"
              onClick={() => more(limit + 12)}
            >
              Ещё фрагменты · {Math.min(12, visible.length - limit)}
            </button>
          )}
        </>
      )}
    </section>
  );
}

export function DocumentPanel({ id }) {
  const { db, bankName, show } = useApp();
  const [detail, setDetail] = useState(null);
  const [error, fail] = useState("");
  const cached = db.docs.find((d) => d.id === id);
  const fetchDetail =
    db.compact || Boolean(cached?.previous && cached.kind === "pdf");
  useEffect(() => {
    if (!fetchDetail) return;
    let pending = true;
    api("state?view=document&doc=" + encodeURIComponent(id) + "&compare=true")
      .then((r) => {
        if (pending) {
          setDetail(r);
          fail("");
        }
      })
      .catch((e) => {
        if (pending) fail(e.message);
      });
    return () => {
      pending = false;
    };
  }, [id, fetchDetail, db.desk?.asOf]);
  const d = fetchDetail ? (detail?.id === id ? detail : null) : cached;
  if (error || !d)
    return (
      <Panel title="Сборник тарифов">
        <p role="status">{error || "Загружаю условия…"}</p>
      </Panel>
    );
  return (
    <Panel title={bankName(d.bank)}>
      <div>
        <b>{d.title}</b>
        <small>
          {date(d.date, true)} · SHA-256 {d.hash.slice(0, 14)}…
        </small>
      </div>
      <div className="flex">
        <External href={"/api/file/" + id}>
          {d.kind === "zip"
            ? "Скачать исходный ZIP"
            : "Открыть " + d.kind.toUpperCase()}
        </External>
        {d.url && <External href={d.url}>Сайт банка</External>}
        {d.origins
          ?.filter((o) => o.url && !o.detached)
          .map((o, i) => (
            <External key={o.url} href={o.url}>
              Ещё один адрес · {i + 1}
            </External>
          ))}
      </div>
      {d.kind === "zip" && <ArchiveText doc={d} key={d.id} />}
      {d.directions && (
        <p className="hint">
          Материал по накоплениям. Комиссии РКО по этому документу не
          рассчитываются.
        </p>
      )}
      {d.contentHash && (
        <small>
          Разделов и строк · {d.sectionCount} · Хеш содержимого{" "}
          {d.contentHash.slice(0, 14)}…
        </small>
      )}
      {d.incomplete?.length > 0 && (
        <p className="hint">
          Разбор неполный, сверьте с оригиналом ·{" "}
          {[...new Set(d.incomplete)].join(", ")}
        </p>
      )}
      {d.previous && (
        <div>
          <BookChanges doc={d} />
          <External href={"/api/file/" + d.previous}>
            Предыдущая версия
          </External>
          {d.kind === "zip" ? null : d.changeType === "layout" ? (
            <p>Файл обновился. Содержание совпадает с предыдущей версией.</p>
          ) : (
            !d.textChanges && (
              <p>Требуют сверки · {d.changed?.join(", ") || "нет"}</p>
            )
          )}
          {d.removed?.length > 0 && <p>Удалены · {d.removed.join(", ")}</p>}
          {d.reusedPages > 0 && (
            <p>Без изменений страниц или строк · {d.reusedPages}</p>
          )}
        </div>
      )}
      {d.active &&
        !d.referenceOnly &&
        (!db.account || db.account.admin) &&
        !d.directions && (
          <Btn icon={Plus} onClick={() => show({ type: "map", id })}>
            Добавить условие из текста
          </Btn>
        )}
      {d.kind !== "zip" && (
        <div>
          <h3>{d.active ? "Сопоставление услуг" : "Архивная версия"}</h3>
          {d.rows
            .filter((r) => r.status !== "rejected")
            .map((r) => (
              <button
                className="line flex"
                key={r.id}
                onClick={() =>
                  show(
                    r.approved || !d.active
                      ? { type: "rate", row: { ...r, bank: d.bank, doc: id } }
                      : { type: "map", id, row: r },
                  )
                }
              >
                <span className="grow">
                  <b>
                    {db.services[r.service][0]} ·{" "}
                    {r.amount === null
                      ? "Уточнить"
                      : money(r.amount, r.service, r.unit)}
                  </b>
                  <small>
                    {r.plan || "Пакет не определён"} · {r.loc}
                  </small>
                  <span className="excerpt">{r.quote}</span>
                </span>
                {r.approved ? (
                  <Check size={18} color="green" />
                ) : (
                  <ChevronRight size={18} />
                )}
              </button>
            ))}
          {!d.rows.length && <Empty>Условия не распознаны автоматически</Empty>}
        </div>
      )}
    </Panel>
  );
}
const feeFields = {
  minimum: "Минимум",
  maximum: "Максимум",
  percent: "Ставка, %",
  fixed: "Фиксированная часть",
};
const tierFields = { lower: "От", upper: "До", ...feeFields };
function FeeTiers({ initial = [] }) {
  const [rows, update] = useState(() =>
    initial.map((tier, key) => ({ tier, key })),
  );
  const next = React.useRef(initial.length);
  return (
    <>
      {rows.map(({ tier, key }, i) => (
        <fieldset className="reviewTier" key={key}>
          <legend>Диапазон {i + 1}</legend>
          <input type="hidden" name="tierId" value={key} />
          <div className="fields">
            {Object.entries(tierFields).map(([field, label]) => (
              <label key={field}>
                {label}
                <input
                  type="number"
                  step="any"
                  name={`tier-${key}-${field}`}
                  defaultValue={tier[field] ?? ""}
                />
              </label>
            ))}
          </div>
          <label>
            Условие применения
            <textarea
              rows={2}
              name={`tier-${key}-condition`}
              defaultValue={tier.condition || ""}
            />
          </label>
          <button
            type="button"
            className="link"
            onClick={() => update(rows.filter((x) => x.key !== key))}
          >
            Убрать диапазон
          </button>
        </fieldset>
      ))}
      <Btn
        type="button"
        icon={Plus}
        onClick={() => update([...rows, { tier: {}, key: next.current++ }])}
      >
        Добавить диапазон
      </Btn>
    </>
  );
}
function readTiers(form) {
  return form.getAll("tierId").map((id, i) => {
    const tier = { condition: form.get(`tier-${id}-condition`) };
    for (const k of Object.keys(tierFields)) {
      const v = form.get(`tier-${id}-${k}`);
      tier[k] = v === "" ? null : Number(v);
    }
    const message = "Диапазон " + (i + 1) + ". ";
    if (!Object.values(tier).some((v) => v !== null && v !== ""))
      throw Error(message + "Заполните или уберите пустой диапазон.");
    for (const [low, high] of [
      ["lower", "upper"],
      ["minimum", "maximum"],
    ]) {
      if (tier[low] != null && tier[high] != null && tier[low] > tier[high])
        throw Error(message + "Нижняя граница больше верхней.");
    }
    return tier;
  });
}
export function Mapping({ id, row, fromReview }) {
  const { db, show, submit, busy, bankName, close } = useApp(),
    d = db.docs.find((d) => d.id === id);
  const [unit, setUnit] = useState(
    row?.unit || db.services[row?.service || "monthly"]?.[1] || "",
  );
  const [rejecting, reject] = useState(false);
  const updateService = (next) => {
    if (!unit || unit === db.services[service]?.[1])
      setUnit(db.services[next]?.[1] || "");
    setService(next);
  };
  const [service, setService] = useState(row?.service || "monthly"),
    [pages, setPages] = useState({}),
    [loc, setLoc] = useState(row?.loc || ""),
    [quote, setQuote] = useState(row?.quote || "");
  useEffect(() => {
    if (!row)
      api("text/" + id).then((items) => {
        setPages(items);
        setLoc(Object.keys(items)[0]);
      });
  }, []);
  const [suggestion, setSuggestion] = useState(""),
    [loading, setLoading] = useState(false);
  async function suggest() {
    setLoading(true);
    try {
      const r = await api("suggest", { quote });
      if (db.services[r.service]) updateService(r.service);
      setSuggestion(r.reason);
    } catch (e) {
      setSuggestion(e.message);
    } finally {
      setLoading(false);
    }
  }
  const [formError, formFail] = useState("");
  const back = () => show({ type: "doc", id });
  const done = fromReview ? close : back;
  if (!d)
    return (
      <Panel title="Проверка условия">
        Сборник уже недоступен. Обновите список.
      </Panel>
    );
  return (
    <Panel title="Проверка условия">
      <div className="mappingSource">
        <Logo bank={d.bank} />
        <span>
          <b>{bankName(d.bank)}</b>
          <small>{d.title}</small>
        </span>
        <button className="link" onClick={back}>
          К сборнику
        </button>
      </div>
      {(!db.account || db.account.admin) && !d.directions ? (
        <form
          className="mappingForm"
          onSubmit={async (e) => {
            e.preventDefault();
            if (rejecting || busy || loading) return;
            const f = new FormData(e.target);
            let tiers;
            formFail("");
            try {
              tiers = readTiers(f);
            } catch (error) {
              formFail(error.message);
              return;
            }
            if (
              await submit("approve/" + id, {
                id: row?.id || "",
                service,
                loc,
                quote,
                amount: f.get("amount") === "" ? null : Number(f.get("amount")),
                tiers,
                ...Object.fromEntries(
                  [
                    "region",
                    "segment",
                    "unit",
                    "period",
                    "currency",
                    "variant",
                    "start",
                    "end",
                    "exception",
                    "category",
                    "clause",
                    "published",
                  ].map((k) => [k, f.get(k)]),
                ),
                ...Object.fromEntries(
                  ["limit", "minimum", "maximum", "percent", "fixed"].map(
                    (k) => [k, f.get(k) ? Number(f.get(k)) : null],
                  ),
                ),
                individual: f.has("individual"),
                plan: f.get("plan"),
                note: f.get("note"),
              })
            )
              done();
          }}
        >
          {!row ? (
            <>
              <Select
                label="Страница или строка"
                options={Object.fromEntries(
                  Object.keys(pages).map((p) => [p, p]),
                )}
                value={loc}
                onChange={(v) => {
                  setLoc(v);
                  setQuote("");
                }}
              />
              <pre>{pages[loc]}</pre>
              <textarea
                maxLength={2000}
                required
                placeholder="Скопируйте нужный фрагмент из текста выше"
                value={quote}
                onChange={(e) => setQuote(e.target.value)}
              />
            </>
          ) : (
            <div className="mappingQuote">
              {row.name && <b>{row.name}</b>}
              <Evidence row={row} />
            </div>
          )}
          <External href={fileTarget(id, loc)}>
            {loc} · Сверить с оригиналом
          </External>
          <div className="mappingService">
            <div className="spread">
              <b>Услуга Альфа-Банка</b>
              <button
                type="button"
                className="link"
                disabled={!quote.trim() || loading}
                onClick={suggest}
              >
                {loading
                  ? "Подбираем…"
                  : db.model
                    ? "Подобрать с ИИ"
                    : "Найти по словарю"}
              </button>
            </div>
            <ServiceSelect value={service} onChange={updateService} />
            {row?.reason && (
              <details>
                <summary>Почему выбрана эта услуга</summary>
                <small>{row.reason}</small>
              </details>
            )}
            {row?.revision && (
              <small>
                Редакция от {row.revision}. Уточните дату вступления в силу по
                документу.
              </small>
            )}
            {suggestion && <small role="status">{suggestion}</small>}
          </div>
          <Input
            block
            required
            name="plan"
            label="Название пакета"
            defaultValue={row?.plan || ""}
            maxLength={160}
          />
          <div className="mappingAmounts">
            <Input
              block
              name="amount"
              type="number"
              step="any"
              min={0}
              label="Ставка"
              defaultValue={String(row?.amount ?? "")}
            />
            <Input
              block
              name="unit"
              label="Единица"
              value={unit}
              onChange={(e) => setUnit(e.target.value)}
            />
          </div>
          <div className="fields">
            <div className="fieldSelect">
              Сегмент
              <Select
                name="segment"
                label="Сегмент"
                defaultValue={row?.segment}
                options={{ "": "Не указан", ЮЛ: "ЮЛ", ИП: "ИП", Все: "Все" }}
              />
            </div>
            <div className="fieldSelect">
              Категория
              <Select
                name="category"
                label="Категория"
                defaultValue={row?.category}
                options={db.categories}
              />
            </div>
            {Object.entries({
              region: "Регион",
              period: "Период",
              currency: "Валюта",
              published: "Опубликовано",
              start: "Действует с",
              end: "Действует до",
              variant: "Вариант",
              clause: "Пункт",
            }).map(([k, label]) => (
              <label key={k}>
                {label}
                <input
                  type={
                    ["start", "end", "published"].includes(k) ? "date" : "text"
                  }
                  name={k}
                  defaultValue={
                    row?.[k] ||
                    {
                      currency: "RUB",
                      variant: "Стандарт",
                    }[k] ||
                    ""
                  }
                />
              </label>
            ))}
          </div>
          <label>
            <input
              type="checkbox"
              name="individual"
              defaultChecked={row?.individual}
            />{" "}
            Индивидуальные условия
          </label>
          <details className="mappingFees" open={Boolean(row?.tiers?.length)}>
            <summary>Лимиты и составная комиссия</summary>
            <div className="fields">
              {Object.entries({ limit: "Лимит", ...feeFields }).map(
                ([k, l]) => (
                  <label key={k}>
                    {l}
                    <input
                      name={k}
                      type="number"
                      step="any"
                      defaultValue={row?.[k] ?? ""}
                    />
                  </label>
                ),
              )}
            </div>
            <FeeTiers initial={row?.tiers} />
          </details>
          <label>
            Исключения и льготы
            <textarea name="exception" rows={2} defaultValue={row?.exception} />
          </label>
          <label>
            Комментарий к условию
            <textarea
              name="note"
              maxLength={2000}
              rows={2}
              defaultValue={row?.note}
            />
          </label>
          <small>
            Сверьте пакет, ставку и срок действия с оригиналом. Проверьте, кому
            доступен тариф.
          </small>
          {formError && <small role="alert">{formError}</small>}
          {rejecting ? (
            <div className="rejectChoice">
              <p>
                Отклонить условие? Оно исчезнет из очереди и не попадёт в
                матрицу.
              </p>
              <div className="flex">
                <Btn
                  type="button"
                  disabled={busy}
                  onClick={() => reject(false)}
                >
                  Отмена
                </Btn>
                <Btn
                  type="button"
                  loading={busy}
                  onClick={async () => {
                    if (
                      await submit("mappings/" + row.id + "/review", {
                        action: "reject",
                      })
                    )
                      done();
                  }}
                >
                  Да, отклонить
                </Btn>
              </div>
            </div>
          ) : (
            <div className="mappingActions">
              <Btn
                view="primary"
                type="submit"
                loading={busy}
                disabled={loading}
              >
                Подтвердить сопоставление
              </Btn>
              {row && (
                <Btn type="button" disabled={busy} onClick={() => reject(true)}>
                  Отклонить
                </Btn>
              )}
            </div>
          )}
        </form>
      ) : (
        <>
          <blockquote>{row?.quote}</blockquote>
          <p>
            {d.directions
              ? "Этот документ относится к накоплениям."
              : "Подтверждать общие тарифы может администратор."}
          </p>
        </>
      )}
    </Panel>
  );
}
export function openSource(bank) {
  const source = document.getElementById("source-" + bank);
  if (!source) return;
  source.open = true;
  source.querySelector("summary").focus({ preventScroll: true });
  source.scrollIntoView({ block: "start" });
}

export function Sources() {
  const { db, bankName, show, run, initialBank } = useApp();
  useEffect(() => {
    if (initialBank) openSource(initialBank);
  }, [initialBank]);
  return (
    <section className="card">
      <h2>Банки и новостные ленты</h2>
      {[...Object.keys(db.banks), ...Object.keys(db.feeds)].map((k) => {
        const check = db.checks[k],
          scan = db.catalogScans?.[k],
          feed = !!db.feeds[k];
        return (
          <details key={k} id={"source-" + k}>
            <summary className="line flex">
              {feed ? <span className="logo rss">RSS</span> : <Logo bank={k} />}
              <span className="grow">
                <b>{feed ? k : bankName(k)}</b>
                <small>
                  {check ? date(check.date, true) : "Ещё не проверяли"}
                </small>
                {!feed && (
                  <AddressSummary
                    roster={check?.roster}
                    additional={check?.linkScope?.additional}
                  />
                )}
              </span>
              <CheckResult check={check} feed={feed} />
              <ChevronRight size={16} />
            </summary>
            <div className="source">
              {scan && (
                <details>
                  <summary>
                    Каталог продуктов · {date(scan.date, true)} ·{" "}
                    {scan.found
                      ? `ссылок — ${scan.found}`
                      : "не удалось загрузить"}
                  </summary>
                  <small>
                    Проверено разделов · {scan.logs.length - scan.failed.length}{" "}
                    из {scan.planned}
                    {scan.failed.length && scan.lastSuccess
                      ? " · Последняя загрузка " + date(scan.lastSuccess, true)
                      : ""}
                  </small>
                  {scan.logs.map(([url, message]) => (
                    <div key={url}>
                      <External href={url}>{url}</External>
                      <small>{message}</small>
                    </div>
                  ))}
                </details>
              )}
              <SourceStatus
                causes={db.sourceCauses?.[k]}
                bank={k}
                check={check}
                feed={feed}
                key={check?.date || k}
              />
              <PageVersions bank={k} />
              {!check?.freshness && check?.lastSuccess && (
                <small>
                  Последнее успешное получение · {date(check.lastSuccess, true)}
                </small>
              )}
              {!!db.sourceMap?.[k]?.length && (
                <details className="sourceRegistry">
                  <summary>
                    Источники в реестре · {db.sourceMap[k].length}
                  </summary>
                  {db.sourceMap[k].map((r, i) => (
                    <div key={i}>
                      <b>
                        {[r.title, r.region, r.segment]
                          .filter(Boolean)
                          .join(" · ")}
                      </b>
                      <External href={r.url}>{r.url}</External>
                    </div>
                  ))}
                </details>
              )}
              {!check?.attempts?.length &&
                (
                  check?.logs ||
                  (feed
                    ? [db.feeds[k]]
                    : db.sourceMap?.[k]
                      ? []
                      : db.banks[k][1]
                  ).map((u) => [u, ""])
                ).map(([u, msg], i) => (
                  <div key={i}>
                    <External href={u}>{u}</External>
                    <small>{msg}</small>
                  </div>
                ))}
              {!check?.attempts?.length && !!check?.skipped && (
                <small>Ссылок сверх лимита · {check.skipped}</small>
              )}
              {!db.account || db.account.admin ? (
                <div className="flex">
                  <Btn
                    icon={RefreshCw}
                    disabled={db.running}
                    onClick={() => run(k)}
                  >
                    Проверить
                  </Btn>
                  {!feed && (
                    <Btn onClick={() => show({ type: "upload", bank: k })}>
                      Загрузить файл
                    </Btn>
                  )}
                </div>
              ) : null}
            </div>
          </details>
        );
      })}
    </section>
  );
}
