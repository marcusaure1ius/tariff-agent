import { elapsed } from "./elapsed";
import React from "react";
import { ArrowRight, ChevronRight, Activity } from "lucide-react";
import { Btn, date, External, Logo, Panel, useApp } from "./ui";
import { fileTarget } from "./Evidence";
import "./monitoring.css";
import QueueState from "./QueueState";

const channels = {
  tariffs: "Тарифные материалы",
  news: "Пресс-центры банков",
  feeds: "Новостные ленты",
};
const statuses = {
  checked: "Проверено",
  partial: "Частично",
  failed: "Ошибка",
  empty: "Без материалов",
  queued: "В очереди",
  never: "Нет проверки",
};
const phases = {
  waiting: "Ожидает загрузки",
  collecting: "Скачиваю документы и страницы",
  processing: "Разбираю материалы",
};
const agentLabel = {
  local: "Агент в приложении",
  ready: "Агент на связи",
  unconfigured: "Агент не настроен",
  unavailable: "Агент недоступен",
};
const when = (v) => (v ? date(v, true) + " МСК" : "нет данных");

const stepNames = {
  terms: "Тарифы",
  page: "Страница банка",
  press: "Пресс-центр",
  product: "Продукт",
  file: "Документ",
  catalog: "Каталог",
  rss: "Новостная лента",
};

function CaptureStep({ action }) {
  const step = action?.detail;
  if (action?.phase !== "collecting" || !step || !stepNames[step.kind])
    return null;
  const mins = Math.floor(step.seconds / 60);
  const duration = (mins ? mins + " мин " : "") + (step.seconds % 60) + " с";
  return (
    <small className="captureStep">
      Шаг {step.step} · {stepNames[step.kind]} ·{" "}
      {step.transport === "Chromium" ? "Браузер" : "HTTP"} · {duration}
    </small>
  );
}

export function SweepProgress({ activity, details = false }) {
  const sweep = !activity?.error && activity?.running && activity?.sweep;
  if (!sweep) return null;
  const { completed, total, seconds, previous, roster } = sweep;
  return (
    <div className="sweepProgress" aria-label="Ход полного обхода" role="group">
      <div>
        <b>
          Банки и ленты · {completed} из {total}
        </b>
        {seconds != null && <span>Обход идёт {elapsed(seconds)}</span>}
      </div>
      <progress
        max={total}
        value={completed}
        aria-label="Банки и ленты с завершённой проверкой"
      />
      {previous && (
        <small>
          Прошлый обход тех же банков и лент занял {elapsed(previous.seconds)}
          {previous.partial && " и завершился с пропусками"}.
        </small>
      )}
      {details &&
        (roster ? (
          <>
            <p>Адреса из реестра по завершённым проверкам</p>
            <dl>
              <div>
                <dt>Прочитано</dt>
                <dd>
                  {roster.read} из {roster.total}
                </dd>
              </div>
              <div>
                <dt>Ошибки</dt>
                <dd>{roster.errors}</dd>
              </div>
              <div>
                <dt>Отложено</dt>
                <dd>{roster.deferred}</dd>
              </div>
              <div>
                <dt>Без отметки</dt>
                <dd>{roster.missing}</dd>
              </div>
            </dl>
            <small>
              {completed < total
                ? "Добавим остальные адреса, когда завершатся проверки соответствующих банков и лент."
                : "Все банки и ленты обработаны. Обход закончится после итоговой обработки данных."}
            </small>
          </>
        ) : (
          <small>
            {completed > 0
              ? "По завершённым проверкам нет полной разбивки адресов."
              : "Счётчики адресов появятся после первой завершённой проверки."}
          </small>
        ))}
    </div>
  );
}

export function Monitor() {
  const { db, go, show, activity } = useApp();
  const { desk, job, monitoring } = db;
  const action = activity?.pending?.[0];
  const active = !activity?.error && (activity?.running ?? db.running);
  const last = monitoring.runs[0];
  const name = action && (db.banks[action.key]?.[0] || action.key);
  const issue =
    activity?.processor?.state === "late" ||
    activity?.agent === "unavailable" ||
    activity?.error;
  const message = activity?.error
    ? "Связь с Радаром прервана"
    : active
      ? action
        ? phases[action.phase] + " · " + name
        : activity?.stage || job?.stage || "Начинаю проверку"
      : activity?.processor?.state === "late"
        ? "Нет сигнала от обработчика"
        : last?.status === "failed"
          ? "Проверка прервана"
          : last?.status === "partial"
            ? "Обход завершён с пропусками"
            : last?.finished
              ? "Обход завершён"
              : "Сейчас нет активных проверок";
  return (
    <section className="card monitor" aria-label="Состояние мониторинга">
      <div className="monitorLine">
        <div className="monitorTitle">
          <Activity
            size={20}
            aria-hidden="true"
            className={issue ? "monitorWarn" : active ? "monitorActive" : ""}
          />
          <h2>{message}</h2>
          {active && !activity?.sweep && job?.keys?.length > 0 && (
            <span>
              {job.done.length} из {job.keys.length}
            </span>
          )}
        </div>
        <button className="link" onClick={() => show({ type: "runtime" })}>
          Работа агента <ChevronRight size={16} />
        </button>
      </div>
      <small>
        {activity?.error
          ? "Последние данные · " + when(desk.asOf)
          : active && action?.since
            ? (action.phase === "collecting"
                ? "Загрузка из этого источника с "
                : "Текущий этап с ") + when(action.since)
            : last?.finished
              ? when(last.finished)
              : "Состояние на " + when(desk.asOf)}
        {" · "}
        {monitoring.next
          ? "Следующий обход " + when(monitoring.next)
          : "Расписание отключено"}
      </small>
      {active && <CaptureStep action={action} />}
      <SweepProgress activity={activity} />
      <div className="monitorMetrics">
        {Object.entries(channels).map(([key, title]) => {
          const item = desk[key];
          return (
            <button
              key={key}
              onClick={() => show({ type: "channel", channel: key })}
            >
              <span>{title}</span>
              <strong>
                {item.fresh} <span>из {item.total}</span>
              </strong>
              <small>
                {item.errors
                  ? "Ошибок · " + item.errors
                  : item.withoutArticles
                    ? "Без ссылок на новости\u00a0·\u00a0" +
                      item.withoutArticles
                    : item.unknown === item.total
                      ? "Ещё не проверяли"
                      : item.old
                        ? "Старше суток · " + item.old
                        : "Без ошибок"}
                {item.deferred > 0 && " · Отложено " + item.deferred}
              </small>
            </button>
          );
        })}
        <button onClick={() => go("matrix")}>
          <span>Сверенные ставки</span>
          <strong>{desk.confirmed}</strong>
          <small>
            Банков · {desk.banks} из {desk.tariffs.total}
            {desk.warnings > 0 && " · С предупреждением " + desk.warnings}
          </small>
        </button>
      </div>
      <div className="monitorLine monitorHint">
        <span>
          Первые три показателя учитывают и частичные проверки за 24 часа.
        </span>
        <button className="link" onClick={() => go("review")}>
          Вопросы эксперту · {db.review.total} <ArrowRight size={16} />
        </button>
      </div>
    </section>
  );
}

export function ChannelPanel({ channel }) {
  const { db, go, close } = useApp();
  const summary = db.desk[channel];
  return (
    <Panel title={channels[channel]}>
      <p>
        За сутки проверено {summary.fresh} из {summary.total}. Частично —{" "}
        {summary.partial}.
      </p>
      <p className="hint">
        {channel === "tariffs"
          ? "Успешный разбор файла или таблицы обновляет дату получения материалов. Ставки входят в матрицу только после сверки."
          : channel === "news"
            ? "Если найдены только знакомые публикации, проверка успешна. Если страница открылась, но ссылок на новости нет, сохраняем дату последней успешной проверки."
            : "Успешная проверка источника учитывается и тогда, когда новых публикаций нет."}
      </p>
      <p className="hint">
        Ошибка означает, что материал не удалось загрузить или разобрать. По
        отложенной ссылке запрос ещё не отправляли.
      </p>
      {summary.rows.map((r) => (
        <button
          className="line channelLine"
          key={r.key}
          onClick={() => {
            close();
            go("sources", r.key);
          }}
        >
          <span className="spread">
            <b>{db.banks[r.key]?.[0] || r.key}</b>
            <span className={"tag " + (r.fresh ? "" : "amber")}>
              {statuses[r.status]}
            </span>
          </span>
          <small>Попытка · {when(r.attemptedAt)}</small>
          <small>Успешная проверка · {when(r.lastSuccess)}</small>
          {r.withoutArticles > 0 && (
            <small className="channelCause">
              Открылись без ссылок на новости · {r.withoutArticles}
            </small>
          )}
          {!!r.causes?.length && (
            <small className="channelCause">
              {r.causes.map((c) => c.label + " · " + c.count).join(" / ")}
            </small>
          )}
          {(r.errors > 0 || r.deferred > 0) && (
            <small>
              {r.errorOrigins ? (
                <>
                  Ошибок по реестру · {r.errorOrigins.registered} · По
                  дополнительным ссылкам · {r.errorOrigins.additional}
                </>
              ) : (
                <>Ошибок · {r.errors}</>
              )}{" "}
              &nbsp; Отложено · {r.deferred}
            </small>
          )}
        </button>
      ))}
    </Panel>
  );
}

export function RuntimePanel() {
  const { db, go, show, close, activity } = useApp();
  const { monitoring, job } = db;
  const processor = activity?.processor;
  const active = !activity?.error && (activity?.running ?? db.running);
  return (
    <Panel title="Работа агента">
      <h3>
        {activity?.error
          ? "Не удалось получить статус"
          : agentLabel[activity?.agent] || "Проверяю связь"}
      </h3>
      <p>
        {db.model
          ? "Для ответов в чате подключена языковая модель."
          : "Подключены поиск в собранных данных и разбор по правилам. Языковая модель отключена."}
      </p>
      <Btn view="primary" onClick={() => show({ type: "ask" })}>
        Спросить агента
      </Btn>
      <h3>Фоновые проверки</h3>
      <p>
        {processor?.state === "current"
          ? "Обработчик на связи"
          : processor?.state === "late"
            ? "Сигнал от обработчика задерживается"
            : "Нет отметки от обработчика"}
      </p>
      {processor?.at && <small>Сигнал · {when(processor.at)}</small>}
      <p>
        {activity?.error
          ? "Не удалось обновить список заданий"
          : active
            ? activity?.stage || job?.stage
            : "Активных заданий нет"}
      </p>
      <SweepProgress activity={activity} details />
      {active &&
        activity?.pending?.map((p) => (
          <div className="line" key={p.key}>
            <b>{db.banks[p.key]?.[0] || p.key}</b> · {phases[p.phase]}
            <small>С {when(p.since)}</small>
            <CaptureStep action={p} />
          </div>
        ))}
      {job && (!activity?.checkpoint || activity.checkpoint[0] === job.id) && (
        <small>
          Последняя отметка задания ·{" "}
          {when(job.updated || job.finished || job.created)}
        </small>
      )}
      <p>
        Обновлено документов за сутки · {db.desk.revisions}. Новых публикаций за
        сутки · {db.desk.newArticles}.
      </p>
      <QueueState db={db} activity={activity} compact />
      <button
        type="button"
        className="link"
        onClick={() => show({ type: "extraction" })}
      >
        Очередь и расходы за день ·{" "}
        {Number(db.budget.spent).toLocaleString("ru-RU")} ₽
      </button>
      <p>
        {monitoring.next
          ? "Следующая проверка · " + when(monitoring.next)
          : "Запуск по расписанию отключён"}
      </p>
      <Btn
        onClick={() => {
          close();
          go("sources");
        }}
      >
        История запусков и источники
      </Btn>
    </Panel>
  );
}

const reasons = {
  conflict: [
    "Спор",
    "У источников одного приоритета разные условия. До решения ставка не участвует в сравнении.",
  ],
  area: [
    "Местные условия",
    "Не удалось подтвердить ставку для региона. Общая ставка может быть неприменима.",
  ],
  unverified: [
    "На сверке",
    "В документах есть условие. Его ещё нужно подтвердить.",
  ],
  research: [
    "Нужны данные",
    "В источнике пока не подтверждены все параметры услуги.",
  ],
  closedPlan: [
    "План закрыт",
    "По этому плану банк обслуживает прежних клиентов. Цены для нового подключения по выбранным условиям не подтверждены.",
  ],
  scope: [
    "Нет привязки",
    "В найденных строках не подтверждён регион или сегмент.",
  ],
  elsewhere: [
    "Другой профиль",
    "Строки не подходят под выбранный регион или сегмент.",
  ],
  future: ["Позже", "На эту дату условие ещё не вступило в силу."],
  expired: [
    "Срок истёк",
    "Не найдено действующее продолжение предыдущей редакции.",
  ],
  selected: [
    "Нет в пакете",
    "В других пакетах есть данные. Для выбранного пакета ставка не подтверждена.",
  ],
  missing: [
    "Нет ставки",
    "В собранных документах нет подтверждённой ставки по этой услуге.",
  ],
  failed: [
    "Сбой загрузки",
    "Не удалось получить тарифные материалы в последней проверке.",
  ],
  unknown: [
    "Нет проверки",
    "Источник ещё не проверяли для сбора тарифных документов.",
  ],
};

export function gapKey(counts, check, other) {
  if (other) return "selected";
  for (const key of Object.keys(reasons)) if (counts?.[key]) return key;
  if (check?.status === "failed") return "failed";
  return check?.attemptedAt ? "missing" : "unknown";
}
// Show only references that are safe to read out of context. Comparisons use
// the server's confirmed rows and never receive these amounts.
function isScale(x) {
  if (
    x.kind !== "alfaBook" ||
    !["own", "person", "withdraw"].includes(x.service) ||
    !Array.isArray(x.bands) ||
    !x.bands.length ||
    x.bands.at(-1).through !== null
  )
    return false;
  return x.bands.every(
    (band, index) =>
      band.over === (index ? x.bands[index - 1].through : 0) &&
      (band.through === null
        ? index === x.bands.length - 1
        : Number.isSafeInteger(band.through) && band.through > band.over) &&
      Number.isFinite(band.percent) &&
      band.percent >= 0 &&
      (band.perTransfer === undefined ||
        (x.service !== "withdraw" &&
          Number.isSafeInteger(band.perTransfer) &&
          band.perTransfer > 0)) &&
      (band.minimum === undefined ||
        (x.service === "withdraw" &&
          index === 0 &&
          Number.isSafeInteger(band.minimum) &&
          band.minimum > 0)),
  );
}

const scaleAmount = (value) => value.toLocaleString("ru-RU") + " ₽";
const scaleFee = (band) =>
  band.percent ? band.percent.toLocaleString("ru-RU") + "%" : "0 ₽";

function supplement(x) {
  const extra = x.bands.find((b) => b.perTransfer)?.perTransfer;
  if (extra) return "+ " + scaleAmount(extra) + " за платный перевод";
  const first = x.bands[0];
  if (first.minimum)
    return (
      "Минимум " +
      scaleAmount(first.minimum) +
      (first.through ? " в первом диапазоне" : "")
    );
  return "";
}

function scaleRange({ over, through }) {
  if (through == null)
    return over ? "Свыше " + scaleAmount(over) : "Любая сумма";
  return (
    (over ? "Свыше " + scaleAmount(over) + " " : "") +
    (over ? "до " : "До ") +
    scaleAmount(through) +
    " включительно"
  );
}

function CommissionScale({ item }) {
  const bands = item.bands;
  const fixed = bands.find((x) => x.perTransfer)?.perTransfer;
  return (
    <section className="commissionScale" aria-label="Шкала комиссии">
      <dl>
        {bands.map((band) => (
          <div key={band.over}>
            <dt>{scaleRange(band)}</dt>
            <dd>
              {scaleFee(band)}
              {band.perTransfer && " + " + scaleAmount(band.perTransfer)}
              {band.minimum && ", мин. " + scaleAmount(band.minimum)}
            </dd>
          </div>
        ))}
      </dl>
      {bands.length > 1 && (
        <p>
          При переходе через порог процент рассчитывается отдельно для каждой
          части суммы.{" "}
          {fixed && "Фиксированная плата берётся один раз за платный перевод."}
          {bands[0].minimum &&
            "Минимум применяется к сумме комиссий, только если снятие затрагивает первый диапазон."}
        </p>
      )}
    </section>
  );
}

export function gapPrices({ references, counts, issue, other }) {
  if (issue || other || counts?.conflict || counts?.area) return [];
  return references.filter(
    (x) =>
      x.kind !== "closed" &&
      !x.restricted &&
      !x.counterUnclear &&
      !x.warning &&
      !x.comparable &&
      x.doc &&
      x.loc &&
      x.quote &&
      x.source &&
      x.plan &&
      (x.bands
        ? isScale(x)
        : Number.isFinite(x.amount) && x.amount >= 0 && x.unit) &&
      (isBook(x) ||
        (!x.kind && x.region === "Москва" && ["ИП", "ЮЛ"].includes(x.segment))),
  );
}

function rateLabel(x) {
  if (x.bands)
    return isScale(x)
      ? x.bands.map(scaleFee).join(" → ")
      : "Требуется проверка шкалы";
  const rub = (n) => n.toLocaleString("ru-RU");
  const alternative = x.waiver ? rub(x.waiver.amount) + " или " : "";
  return alternative + rub(x.amount) + " " + x.unit;
}

function ReferenceSummary({ items, id }) {
  const shown = items.slice(0, 3);
  const first = shown[0];
  return (
    <span className="referencePreview" id={id}>
      <span className="referenceLabel">Без сравнения</span>
      <span>
        {first.kind === "paired" && first.service === "monthly"
          ? "Лицензия АО «Точка» · месяц с операциями"
          : isBook(first)
            ? "Сборник · регион не подтверждён"
            : ["Калькулятор", first.region, first.segment].join(" · ")}
      </span>
      {shown.map((x) => (
        <span className="referenceLine" key={[x.doc, x.plan].join("/")}>
          <span>{x.plan}</span>
          <b>{rateLabel(x)}</b>
          {isScale(x) && (
            <>
              {x.bands[0].percent === 0 && x.bands[0].through && (
                <span>Бесплатно до {scaleAmount(x.bands[0].through)}</span>
              )}
              {supplement(x) && <span>{supplement(x)}</span>}
            </>
          )}
          {x.limit > 0 && (
            <span>
              Сверх {x.limit} платежей{" "}
              {x.kind === "scan" ? "за период" : "в месяц"}
            </span>
          )}
          {x.qualifier && <span>{x.qualifier}</span>}
          {x.waiver?.metric === "monthlyIncomingAtMost" && (
            <span>
              0 ₽ при зачислениях до {x.waiver.atMost.toLocaleString("ru-RU")} ₽
              включительно за месяц
            </span>
          )}
          {x.waiver?.metric === "monthlyIncoming" && (
            <span>
              Бесплатно при поступлениях от{" "}
              {x.waiver.atLeast.toLocaleString("ru-RU")} ₽ в месяц
            </span>
          )}
        </span>
      ))}
      <span className="referenceLink">
        {items.length > shown.length
          ? "Ещё " + (items.length - shown.length) + " · "
          : ""}
        Условия и источник
      </span>
    </span>
  );
}

function bookGapText(gap, service) {
  if (!Array.isArray(gap?.services) || !gap.services.includes(service))
    return null;
  if (gap.reason === "otherDay")
    return "Справочные цены из сборников доступны только за текущий день. Для подтверждённых ставок действует дата, выбранная в матрице.";
  if (gap.reason === "unconfirmed")
    return "Нет подтверждения, что сегодня удалось получить сборник. Проверьте результат загрузки в источниках банка.";
  if (
    gap.reason === "earlier" &&
    /^\d{4}-\d{2}-\d{2}$/.test(gap.lastCheckedDay)
  ) {
    const day = gap.lastCheckedDay.split("-").reverse().join(".");
    return `Последний обход банка был ${day}. Для справочных цен нужна сегодняшняя проверка сборника.`;
  }
  return null;
}

export function Gap({
  bank,
  service,
  counts,
  filters,
  issue,
  other,
  plan,
  prices = [],
  references = [],
  referenceGap,
}) {
  const { db, show, bankName } = useApp();
  const check = db.checks[bank]?.freshness?.tariffs;
  const list = references.some(isBook);
  const previewId = React.useId();
  const kind =
    list && !issue && !other
      ? references.every((x) => x.kind === "closed")
        ? "closedPlan"
        : "scope"
      : gapKey(counts, check, other);
  const bookNote = !list && bookGapText(referenceGap, service);
  const label =
    bookNote &&
    !issue &&
    !references.length &&
    kind === "missing" &&
    referenceGap.reason === "earlier"
      ? "Нет свежей проверки"
      : reasons[kind][0];
  return (
    <button
      className="gapButton"
      aria-describedby={prices.length ? previewId : undefined}
      aria-label={
        bankName(bank) +
        " · " +
        db.services[service][0] +
        " · " +
        label +
        (list ? " · цены из сборника" : "")
      }
      onClick={() =>
        show({
          type: "gap",
          bank,
          service,
          counts,
          filters,
          issue,
          kind,
          plan,
          references,
          bookNote,
          label,
        })
      }
    >
      {prices.length ? (
        <ReferenceSummary id={previewId} items={prices} />
      ) : (
        <span>
          {label}
          {references.length > 0 && (
            <small>
              {list ? "В сборнике" : "В калькуляторе"} · {references.length}
            </small>
          )}
        </span>
      )}
      <ChevronRight size={14} />
    </button>
  );
}
function isBook(item) {
  return [
    "published",
    "printed",
    "closed",
    "scan",
    "paired",
    "alfaBook",
  ].includes(item.kind);
}
function Companion({ item }) {
  const fee = item.service === "monthly";
  return (
    <details className="bookPassages">
      <summary>
        {fee ? "Лицензия АО «Точка»" : "Платёж в другой банк"} ·{" "}
        {rateLabel(item)}
      </summary>
      <p>
        {fee
          ? "За месяц с операциями"
          : "Сверх " + item.limit + " платежей в месяц"}{" "}
        · с {item.publishedStart.split("-").reverse().join(".")}
      </p>
      <pre>{item.quote}</pre>
      <div className="flex">
        <External href={fileTarget(item.doc, item.loc)}>{item.loc}</External>
        <External href={item.source}>
          {fee ? "Тарифы АО «Точка»" : "Сборник банка"}
        </External>
      </div>
    </details>
  );
}
function PackageList({ items }) {
  if (!items.length) return null;
  const title = items[0];
  const rub = (n) => Number(n).toLocaleString("ru-RU") + " ₽";
  return (
    <section className="publicPackages" aria-label="Цены из сборника">
      <h3>Цены из сборника</h3>
      {title.kind === "alfaBook" ? (
        <p>
          У каждого пакета своя редакция. Дата начала действия и регион требуют
          подтверждения. Эти цены не влияют на сравнение и рейтинг.
        </p>
      ) : title.kind === "paired" ? (
        <p>
          АО «Точка» указывает плату за лицензию, Банк Точка — цену перевода. У
          каждого документа своя дата начала действия. Регион не подтверждён.
          Эти цены не влияют на сравнение и рейтинг.
        </p>
      ) : title.kind === "scan" ? (
        <p>
          Цены сверены с таблицей на первой странице от{" "}
          {title.printedOn.split("-").reverse().join(".")}. Регион и начало
          действия не подтверждены. Цены показаны для справки и не участвуют в
          сравнении и рейтинге.
        </p>
      ) : title.kind === "closed" ? (
        <p>
          Подключение закрыто с{" "}
          {title.closedSince.split("-").reverse().join(".")}. Годовую плату
          показываем для справки. Она не участвует в сравнении и рейтинге.
        </p>
      ) : title.kind === "printed" ? (
        <p>
          Банк указал дату обновления документа. Начало действия и регион не
          подтверждены. Цены видны для справки и не влияют на сравнение и
          рейтинг.
        </p>
      ) : (
        <p>
          Банк указал цены для ИП и юридических лиц с расчётным счётом в рублях.
          Регион действия не подтверждён. Сравнение и рейтинг эти цены не
          учитывают.
        </p>
      )}
      <small>
        {title.index && (
          <>
            <External href={title.index}>{title.indexQuote}</External> ·{" "}
          </>
        )}
        Проверено {date(title.observed, true)}
      </small>
      {items.map((x) => (
        <details key={x.plan} className="sourceContext">
          <summary>
            <span>
              {x.plan} · {rateLabel(x)}
              {(x.restricted || x.qualifier) && (
                <small>
                  {[
                    x.restricted && "По решению банка",
                    x.qualifier,
                    isScale(x) && supplement(x),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              )}
            </span>
            <ChevronRight size={16} aria-hidden="true" />
          </summary>
          {x.edition && (
            <small>
              Редакция от {x.edition.split("-").reverse().join(".")}
            </small>
          )}
          {x.publishedStart && (
            <small>
              Редакция от {x.publishedStart.split("-").reverse().join(".")}
            </small>
          )}
          {x.updatedOn && (
            <small>
              Обновлено банком · {x.updatedOn.split("-").reverse().join(".")}
            </small>
          )}
          {x.limit != null && (
            <p>
              Сверх {x.limit} включённых платежей{" "}
              {x.counterUnclear
                ? "· период не подтверждён"
                : x.kind === "scan"
                  ? "за период обслуживания"
                  : "в месяц"}
            </p>
          )}
          <p>{x.note}</p>
          {isScale(x) && <CommissionScale item={x} />}
          {x.serviceScope && <p>{x.serviceScope}</p>}
          {x.prepaid?.length > 0 && (
            <dl className="prepaidPrices">
              {x.prepaid.map((v) => (
                <div key={v.months}>
                  <dt>
                    За {v.months} {v.months === 3 ? "месяца" : "месяцев"}
                  </dt>
                  <dd>
                    {rub(v.amount)}{" "}
                    <External href={fileTarget(x.doc, v.loc)}>{v.loc}</External>
                  </dd>
                </div>
              ))}
            </dl>
          )}
          <details className="bookPassages">
            <summary>
              {x.kind === "scan" ? "Как читать таблицу" : "Фрагменты документа"}
              <ChevronRight size={16} aria-hidden="true" />
            </summary>
            {[x, x.allowance, x.exclusions, ...(x.conditions || [])]
              .filter(Boolean)
              .map((y, i) => (
                <div key={i}>
                  <External href={fileTarget(x.doc, y.loc)}>{y.loc}</External>
                  <pre>{y.quote}</pre>
                </div>
              ))}
          </details>
          {x.companion && <Companion item={x.companion} />}
          <div className="flex">
            <External href={fileTarget(x.doc, x.loc)}>Цена · {x.loc}</External>
            {x.counterLoc && x.counterLoc !== x.loc && (
              <External href={fileTarget(x.doc, x.counterLoc)}>
                Расчёт · {x.counterLoc}
              </External>
            )}
            {x.rule && x.rule !== x.loc && (
              <External href={fileTarget(x.doc, x.rule)}>
                {x.kind === "alfaBook" ? "Подключение" : "Условия"} · {x.rule}
              </External>
            )}
            <External href={x.source}>
              {x.kind === "paired" && x.service === "monthly"
                ? "Тарифы АО «Точка»"
                : "Сборник банка"}
            </External>
          </div>
        </details>
      ))}
    </section>
  );
}

export function GapPanel({
  references = [],
  bookNote,
  label,
  bank,
  service,
  counts,
  filters,
  issue,
  kind,
  plan,
}) {
  const { db, go, close, bankName, show } = useApp();
  const check = db.checks[bank]?.freshness?.tariffs;
  const list = references.filter(isBook);
  const calculator = references.filter((x) => !isBook(x));
  const fromAlfaBook =
    !issue && kind === "scope" && list[0]?.kind === "alfaBook";
  return (
    <Panel title={fromAlfaBook ? "Условия пакетов" : "Почему нет ставки"}>
      <div className="flex">
        <Logo bank={bank} />
        <b>
          {bankName(bank)} · {db.services[service][0]}
        </b>
      </div>
      <small>
        {[
          plan,
          filters.as_of?.split("-").reverse().join("."),
          filters.region,
          filters.segment,
        ]
          .filter(Boolean)
          .join(" · ")}
      </small>
      {!fromAlfaBook && (
        <>
          <h3>{label || reasons[kind][0]}</h3>
          {(!bookNote || kind !== "missing" || issue) && (
            <p>{issue?.reason || reasons[kind][1]}</p>
          )}
          {bookNote && <p className="bookGapNote">{bookNote}</p>}
        </>
      )}
      {issue?.source && (
        <External href={issue.source}>Региональный источник</External>
      )}
      {issue?.options?.map((o) => (
        <button
          className="line"
          key={o.id}
          onClick={() => show({ type: "doc", id: o.doc })}
        >
          {o.loc} · {o.quote}
        </button>
      ))}
      {counts &&
        Object.entries(counts)
          .filter(([key]) => !["area", "conflict"].includes(key))
          .map(([k, n]) => (
            <div key={k} className="spread line">
              <span>{reasons[k]?.[0]}</span>
              <b>{n}</b>
            </div>
          ))}
      <PackageList items={list} />
      {calculator.length > 0 && (
        <>
          <h3>Условия в калькуляторе</h3>
          <p className="hint">
            Сценарий для Москвы, {calculator[0].segment}, активный месяц без
            аванса и дополнительных опций. Эти цифры взяты из сверенной редакции
            для расчёта. Применимость к выбранному профилю на дату не
            подтверждена. В сравнении они не участвуют.
          </p>
          {calculator.map((x) => (
            <details key={x.plan} className="sourceContext">
              <summary>
                {x.plan} · {rateLabel(x)}
              </summary>
              {x.limit != null && x.limit > 0 && (
                <p>Сверх {x.limit} включённых платежей в месяц</p>
              )}
              {x.note && <p>{x.note}</p>}
              {x.warning && <p>{x.warning.reason}</p>}
              <small>
                {x.start
                  ? "В документе указано начало действия " + x.start
                  : "Дата начала действия не установлена"}
              </small>
              <pre>{x.quote}</pre>
              <div className="flex">
                <External href={fileTarget(x.doc, x.loc)}>{x.loc}</External>
                <External href={x.source}>Сборник банка</External>
              </div>
            </details>
          ))}
        </>
      )}
      <h3>Проверки банка</h3>
      <p>
        Последняя попытка · {when(check?.attemptedAt)}
        <br />
        Последний успешный разбор · {when(check?.lastSuccess)}
      </p>
      {check && (
        <p>
          Ошибок · {check.errors}. Отложенных ссылок · {check.deferred}.
        </p>
      )}
      <div className="flex">
        <Btn
          onClick={() => {
            close();
            go("sources", bank);
          }}
        >
          Источники банка
        </Btn>
        {["conflict", "unverified", "research", "scope"].includes(kind) && (
          <Btn
            onClick={() => {
              close();
              go("review", bank);
            }}
          >
            Проверка условий
          </Btn>
        )}
      </div>
    </Panel>
  );
}
