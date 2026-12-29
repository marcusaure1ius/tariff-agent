import React, { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  MessageSquareText,
  Radar,
} from "lucide-react";
import { useApp, External, Logo } from "./ui";

const labels = {
  launch: "Анонс банка",
  feature: "Обновление продукта",
  terms: "Условия обслуживания",
  report: "Сообщение СМИ",
  found: "Впервые в каталоге",
  news: "Публикация",
};
const format = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  timeZone: "Europe/Moscow",
});
const shortDate = (day) => format.format(new Date(day));
export function MarketBrief({ items, products = false, filtered = false }) {
  const { db, show, bankName, go } = useApp();
  const [expanded, setExpanded] = useState(false);
  // Time-sensitive terms take precedence in the news digest.
  const imminent = (item) =>
    item.kind === "terms" &&
    item.effective >= db.today &&
    Date.parse(item.effective) - Date.parse(db.today) <= 7 * 86400000;
  const picks = (
    products
      ? items
      : [...items].sort((a, b) => Number(imminent(b)) - Number(imminent(a)))
  ).slice(0, 5);
  const groups = db.intelligence?.rows || [];
  if (!picks.length && filtered) return null;
  return (
    <aside className="card marketBrief" aria-label="Выводы агента">
      <div className="briefHeader">
        <Radar size={19} aria-hidden />
        <h2>Главное за 30 дней</h2>
        {picks.length > 1 && (
          <button
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? "Свернуть" : "Ещё " + (picks.length - 1)}
            <ChevronDown size={16} />
          </button>
        )}
      </div>
      {!picks.length && (
        <p className="briefQuiet">
          {products
            ? "Нет новых сообщений о запусках или изменениях продуктов."
            : "Значимых публикаций по ММБ за этот период пока нет."}
        </p>
      )}
      {picks.slice(0, expanded ? picks.length : 1).map((item) => {
        const row = groups.find(
          (r) => r.key === item.family && r.cells[item.bank],
        );
        const name = db.banks[item.bank] ? bankName(item.bank) : item.source;
        let insight = "";
        if (imminent(item))
          insight =
            "Новые условия вступают в силу " +
            (item.effective === db.today
              ? "сегодня"
              : shortDate(item.effective)) +
            ".";
        else if (item.kind === "launch" && row) {
          if (row.launches.length > 1)
            insight =
              "За 30 дней о таком продукте сообщили несколько банков (" +
              row.launches.map(bankName).join(", ") +
              ").";
          else if (item.bank !== "alfa")
            insight = row.cells.alfa
              ? "У Альфы есть предложение того же типа."
              : "Аналог в Альфе пока не подтверждён.";
        }
        const ask =
          item.question ||
          "Что известно об этом событии и какие условия Альфы стоит проверить?";
        return (
          <div className="briefStory" key={item.id}>
            <div>
              <div className="briefMeta">
                {db.banks[item.bank] && <Logo bank={item.bank} />}
                <strong>{name}</strong>
                <span>{labels[item.kind]}</span>
                <time dateTime={item.date}>{shortDate(item.date)}</time>
              </div>
              <h3>
                <External href={item.url}>{item.title}</External>
              </h3>
              {item.summary && item.summary !== item.title && (
                <p>{item.summary}</p>
              )}
            </div>
            <div className="briefNext">
              {insight && <strong>{insight}</strong>}
              <p>
                {item.question ||
                  (insight && item.kind === "launch"
                    ? "Сопоставить требования к клиенту и условия подключения."
                    : item.advice)}
              </p>
              <div>
                {row && item.bank !== "alfa" && (
                  <button
                    onClick={() =>
                      show({ type: "product", id: row.key, bank: item.bank })
                    }
                  >
                    Сравнить с Альфой <ArrowRight size={15} />
                  </button>
                )}
                {item.kind === "terms" && db.banks[item.bank] && (
                  <button onClick={() => go("docs", item.bank)}>
                    Сборники банка <ArrowRight size={15} />
                  </button>
                )}
                <button
                  onClick={() =>
                    show({
                      type: "ask",
                      question: (
                        "По материалу «" +
                        name +
                        "» от " +
                        shortDate(item.date) +
                        " «" +
                        item.title +
                        "». " +
                        ask
                      ).slice(0, 800),
                    })
                  }
                >
                  <MessageSquareText size={15} /> Спросить агента
                </button>
              </div>
            </div>
          </div>
        );
      })}
    </aside>
  );
}
