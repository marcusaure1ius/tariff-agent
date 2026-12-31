import React from "react";
import { ChevronRight } from "lucide-react";
import { External, date } from "./ui";
import { fileTarget } from "./Evidence";
import "./bookChanges.css";

const isID = (id) => typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
const amount = /\d\s*(?:%|₽|руб(?:\.|л))/iu;

function repeated(text) {
  const lines = text.split("\n");
  for (let n = 1; n <= lines.length / 2; n++) {
    if (lines.length % n === 0 && lines.every((x, i) => x === lines[i % n]))
      return [lines.slice(0, n).join("\n"), lines.length / n];
  }
  return [text, 1];
}

function Reading({ part, label }) {
  const [value, count] = part.truncated ? [part.text, 1] : repeated(part.text);
  return (
    <div className="bookSide">
      <strong>{label}</strong>
      {value ? (
        <p>
          {value
            .split(/(\d+(?:[ \u00a0]\d{3})*(?:[,.]\d+)?\s*(?:%|₽|руб\.?))/giu)
            .map((text, i) => (i % 2 ? <mark key={i}>{text}</mark> : text))}
        </p>
      ) : part.truncated ? (
        <small>Строка целиком доступна в оригинале.</small>
      ) : (
        <small>Фрагмент отсутствует</small>
      )}
      {count > 1 && <small>Повторов в тексте · {count}</small>}
      {value && part.truncated && (
        <small>Показана часть текста. Откройте оригинал.</small>
      )}
    </div>
  );
}

const hasAmount = (x) =>
  x.blocks.some((b) => amount.test(b.before.text) || amount.test(b.after.text));

export function BookChanges({ doc }) {
  const delta = doc.textChanges;
  if (
    !isID(doc.previous) ||
    !isID(doc.id) ||
    doc.kind !== "pdf" ||
    doc.changeType === "layout"
  )
    return null;
  if (
    !delta ||
    delta.previous !== doc.previous ||
    delta.current !== doc.id ||
    delta.previous === delta.current ||
    !Array.isArray(delta.pages) ||
    !delta.pages.every((x) => /^Стр\. [1-9]\d{0,4}$/.test(x.loc))
  )
    return (
      <p className="hint">
        Сравнение текста недоступно. Сверьте обе редакции PDF.
      </p>
    );

  const pages = delta.pages;
  const focus = pages.find(hasAmount) || pages[0];
  return (
    <section className="bookCompare" aria-label="Сравнение редакций PDF">
      <h3>Что изменилось в PDF</h3>
      <p className="bookInfo">
        {delta.total
          ? "Страниц с отличиями в тексте · " + delta.total + ". "
          : "Извлечённый текст совпадает. "}
        Текст сравнивается по номеру страницы. Проверьте колонки, сноски и срок
        действия по оригиналам.
      </p>
      {pages.map((p) => (
        <details key={p.loc} open={p === focus}>
          <summary>
            <ChevronRight size={16} aria-hidden="true" />
            {p.loc}
            {hasAmount(p) && <span>Сумма или процент</span>}
          </summary>
          {p.blocks.map((b, i) => (
            <div className="bookBlock" key={i}>
              {b.context && <p className="bookContext">{b.context}</p>}
              <div className="bookPair">
                <Reading label="Было" part={b.before} />
                <Reading label="Стало" part={b.after} />
              </div>
            </div>
          ))}
          {p.more && <small>Есть отличия за пределами показанных строк.</small>}
          <div className="bookFiles">
            {p.left && (
              <External href={fileTarget(doc.previous, p.loc)}>
                {"Прежний PDF · " + p.loc.toLowerCase()}
              </External>
            )}
            {p.right && (
              <External href={fileTarget(doc.id, p.loc)}>
                {"Новый PDF · " + p.loc.toLowerCase()}
              </External>
            )}
          </div>
        </details>
      ))}
      {delta.total > pages.length && (
        <small>
          Показано страниц с отличиями · {pages.length} из {delta.total}
        </small>
      )}
      <p className="bookInfo">
        Время получения по Москве. Прежняя редакция ·{" "}
        {date(delta.previousAt, true)}. Новая · {date(delta.currentAt, true)}.
      </p>
    </section>
  );
}
