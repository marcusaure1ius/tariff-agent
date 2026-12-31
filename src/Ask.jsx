import React, { useState } from "react";
import { Input } from "@alfalab/core-components-input";
import { ArrowUp, FileSearch } from "lucide-react";
import Dictation from "./Dictation";
import { fileTarget } from "./Evidence";
import { bandSummary, FeeBands } from "./FeeBands";
import { PagePanel } from "./OfficialPages";
import { SiteDraft, SiteCitation } from "./SiteReply";
import { api, useApp, Btn, Logo, Panel, External, money } from "./ui";

export default function Ask({ question = "" }) {
  const { db, bankName, go, close, show, submit, busy } = useApp();
  const [voice, talk] = useState(false);
  const [observedPage, viewPage] = useState(null);
  const [q, set] = useState(question),
    [result, answer] = useState(),
    [loading, wait] = useState(false);
  async function background() {
    if (loading || voice || q.trim().length < 2) return;
    wait(true);
    try {
      const row = await api("research", {
        question: q.trim(),
        requestId: crypto.randomUUID(),
      });
      close();
      go("research?study=" + row.id);
    } catch (e) {
      answer({ text: e.message });
    } finally {
      wait(false);
    }
  }
  async function send(text) {
    if (!text.trim() || loading || voice) return;
    set(text);
    wait(true);
    try {
      const data = await api("ask", { text });
      answer({
        ...data,
        request: text.trim(),
        requestId: data.watch
          ? crypto.getRandomValues(new Uint32Array(4)).join("-")
          : undefined,
      });
    } catch (e) {
      answer({ text: e.message });
    } finally {
      wait(false);
    }
  }
  const lookup =
    result?.depositLookup ||
    result?.balanceLookup ||
    result?.packageLookup ||
    result?.transferLookup;
  const sourceBank =
    result?.depositBank ||
    result?.balanceBank ||
    result?.packageBank ||
    result?.transferBank;
  if (observedPage)
    return (
      <PagePanel
        id={observedPage}
        initialPlan={
          result?.packageLookup
            ? result.refs?.find((x) => x.page === observedPage)?.plan
            : ""
        }
        onDismiss={() => viewPage(null)}
      />
    );
  return (
    <Panel title="Спросить агента">
      <small>
        {lookup && result.request === q.trim()
          ? result?.transferLookup
            ? "Ответ по тарифному сборнику из Радара. Модель не вызывалась."
            : "Ответ по последней проверке условий банка в Радаре. Модель не вызывалась."
          : result?.siteHistory && result.request === q.trim()
            ? "Ответ по архиву сайтов на сервере Радара. Модель не вызывалась."
            : db.model
              ? "Для части вопросов используется внешняя модель. Используйте только открытые данные."
              : "Поиск по документам и новостям на этом устройстве"}
      </small>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(q);
        }}
      >
        <Input
          block
          value={q}
          maxLength={800}
          onChange={(e) => set(e.target.value)}
          placeholder="Спросите о тарифах или новостях"
          rightAddons={
            <button
              className="send"
              disabled={voice || loading || busy}
              type="submit"
              aria-label="Спросить"
            >
              <ArrowUp size={19} />
            </button>
          }
        />
      </form>
      {db.account && (
        <Dictation
          max={800}
          value={q}
          change={set}
          disabled={busy || loading}
          onBusy={talk}
        />
      )}
      {db.account && (
        <Btn
          icon={FileSearch}
          view="outlined"
          disabled={voice || loading || busy || q.trim().length < 2}
          onClick={background}
        >
          Исследовать в фоне локально
        </Btn>
      )}
      {!loading &&
        !result &&
        [
          "Сравни «Ноль за обслуживание» Альфы и «Простой» Т-Банка для ЮЛ в Москве за месяц с 500 000 ₽ поступлений и 10 внешними платежами.",
          "Сколько стоит платёж в Т-Банке?",
          "Какая ставка за переводы физлицам по пакету «Максимум» Райффайзенбанка в Казани в диапазоне для 800 000 ₽ в месяц?",
          "Какие условия РКО на сайте Т-Банка по пакету «Простой»?",
          "Какие тарифы изменились?",
          "Что изменилось на сайте Сбера по депозитам?",
          "Какая ставка у Точки по «Универсальному+» на 30 дней?",
          "Какая ставка по «айДепозиту» УБРиР на 750 тыс. ₽ на 30 дней?",
          "До скольки принимают заявки на депозит Райффайзенбанка в Иркутске?",
          "Как работает налоговая копилка Точки?",
          "Сравни редакции по накопительному счёту ПСБ с 11.01.2027 при остатке 1 млн ₽",
          "Какие продукты запустили?",
          "Добавь банк Хлынов https://www.bank-hlynov.ru/business/rko-dlya-biznesa/",
        ].map((t) => (
          <button key={t} className="prompt" onClick={() => send(t)}>
            {t}
          </button>
        ))}
      {loading ? (
        <small>Ищу данные…</small>
      ) : (
        result && (
          <div>
            {lookup && result.request !== q.trim() && (
              <p role="status">Предыдущий ответ на вопрос «{result.request}»</p>
            )}
            <div className="answer">
              {result.text
                .split(/(\*\*[^*]+\*\*)/g)
                .map((v, i) =>
                  v.startsWith("**") ? (
                    <strong key={i}>{v.slice(2, -2)}</strong>
                  ) : (
                    v
                  ),
                )}
            </div>
            {result.transferScales?.map((scale) => (
              <FeeBands
                key={scale.plan}
                row={{
                  tiers: scale.tiers,
                  currency: "RUB",
                  packagePrice: { kind: "progressive" },
                }}
                caption={"«" + scale.plan + "» · п. " + scale.clause}
                selectedLower={scale.activeLower}
              />
            ))}
            {result.proposal && (
              <div className="sourceProposal">
                <small>
                  {
                    {
                      page: "Страница тарифов",
                      press: "Пресс-центр",
                      catalog: "Каталог",
                      file: "Сборник",
                    }[result.proposal.kind]
                  }
                </small>
                <External href={result.proposal.url}>
                  {result.proposal.url}
                </External>
                <div className="flex">
                  {!db.account || db.account.admin ? (
                    <Btn
                      view="primary"
                      disabled={busy || q.trim() !== result.request}
                      onClick={async () => {
                        if (await submit("sources", result.proposal))
                          answer({
                            text: "Источник есть в реестре. При следующем обходе агент его проверит.",
                          });
                      }}
                    >
                      Подтвердить источник
                    </Btn>
                  ) : (
                    <p>Добавить источник может администратор.</p>
                  )}
                  <Btn disabled={busy} onClick={() => answer(null)}>
                    Отменить
                  </Btn>
                </div>
              </div>
            )}
            {result.warning && <small>{result.warning}</small>}
            {result.model && (
              <small>
                {result.model}
                {result.tokens ? " · учтено токенов " + result.tokens : ""}
              </small>
            )}
            {result.refs?.map((r) => (
              <div className="citation" key={r.n + ":" + r.url}>
                <External href={r.url}>
                  [{r.n}] {r.bank && db.banks[r.bank] ? bankName(r.bank) : ""}{" "}
                  {r.title}
                  {r.loc && " · " + r.loc} {r.date}
                </External>
                {lookup && r.page && (
                  <button
                    type="button"
                    className="link siteCitation"
                    onClick={() => viewPage(r.page)}
                  >
                    Открыть копию в Радаре
                  </button>
                )}
                {(result.balanceLookup ||
                  result.transferLookup ||
                  result.depositLookup) &&
                  r.fragments?.length > 0 && (
                    <details className="answerProof">
                      <summary>
                        Фрагменты источника [{r.n}] · {r.fragments.length}
                      </summary>
                      {r.fragments.map((piece, index) => (
                        <blockquote key={index}>
                          <small>
                            {/^[0-9a-f]{32}$/u.test(r.file || "") &&
                            /^Стр\. \d+$/u.test(piece.loc || "") ? (
                              <External href={fileTarget(r.file, piece.loc)}>
                                {piece.loc}
                              </External>
                            ) : (
                              piece.loc
                            )}
                          </small>
                          {piece.text}
                          {piece.shortened ? "…" : ""}
                        </blockquote>
                      ))}
                    </details>
                  )}
                {result.siteHistory && (
                  <SiteCitation record={r} onOpen={viewPage} />
                )}
              </div>
            ))}
            {lookup && db.banks[sourceBank] && (
              <button
                type="button"
                className="link siteCitation"
                onClick={() => {
                  close();
                  go("sources", sourceBank);
                }}
              >
                Источники и статус проверки · {bankName(sourceBank)}
              </button>
            )}
            {db.account &&
              (result.siteHistory ||
                result.editionComparison ||
                result.minimumWatch ||
                result.transferLookup ||
                result.packageLookup) &&
              result.watch && (
                <SiteDraft
                  key={result.requestId}
                  result={result}
                  disabled={
                    voice || busy || loading || result.request !== q.trim()
                  }
                />
              )}
            {result.rows?.map((r, i) => (
              <button
                className="line flex"
                key={i}
                onClick={() => show({ type: "rate", row: r })}
              >
                <Logo bank={r.bank} />
                <span className="grow">
                  {bankName(r.bank)} · {r.plan}
                  <small>{db.services[r.service][0]}</small>
                </span>
                <b>
                  {bandSummary(r) ||
                    (r.tiers?.length
                      ? "По диапазонам"
                      : (r.before != null
                          ? money(r.before, r.service, r.unit) + " → "
                          : "") + money(r.amount, r.service, r.unit))}
                </b>
              </button>
            ))}
            {result.news?.map((n, i) => (
              <p key={i}>
                {n.url ? <External href={n.url}>{n.title}</External> : n.title}
              </p>
            ))}
          </div>
        )
      )}
    </Panel>
  );
}
