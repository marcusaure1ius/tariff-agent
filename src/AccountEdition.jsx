import React, { useState } from "react";
import { External, dayLabel } from "./ui";
import { normalizeSearch } from "./noticeSearch";

function matches(text, words) {
  const hay = normalizeSearch(text);
  return words.every((part) => hay.includes(part));
}

// A phrase combining a group, balance and rate must occur in one row.
// Searching a closed disclosure must also reveal the matching unchanged row.
export function matchNotice(entry, bank, words) {
  const text = [
    entry.title,
    entry.body,
    entry.owner,
    bank,
    entry.scope,
    entry.source,
  ]
    .filter(Boolean)
    .join(" ");
  const edition = entry.edition;
  if (!edition) return matches(text, words) ? entry : null;
  const base = [
    text,
    "накопительный счёт",
    edition.scope,
    dayLabel(edition.effective),
  ]
    .filter(Boolean)
    .join(" ");
  if (matches(base, words)) return entry;
  const hits = (edition.groups || [])
    .map((g) => ({
      ...g,
      rows: g.rows.filter((row) =>
        matches(
          [base, g.name, row.band, row.before, row.after].join(" "),
          words,
        ),
      ),
    }))
    .filter((g) => g.rows.length);
  return hits.length ? { ...entry, edition: { ...edition, hits } } : null;
}

export function AccountEdition({ edition: e }) {
  const [changes, only] = useState(e.changed > 0);
  const effective = dayLabel(e.effective);
  const selected =
    e.hits ||
    e.groups
      ?.map((g) => ({
        ...g,
        rows: g.rows.filter((row) => !changes || row.changed),
      }))
      .filter((g) => g.rows.length);
  const hits = e.hits?.reduce((n, g) => n + g.rows.length, 0);
  return (
    <div className="accountEdition">
      {selected?.length > 0 && (
        <details key={hits ? "results" : "full"} open={hits ? true : undefined}>
          <summary>
            {hits
              ? "Строк по запросу · " + hits
              : e.changed
                ? "Сравнить ставки · различий " + e.changed + " из " + e.total
                : "Сверить совпавшие ставки · " + e.total}
          </summary>
          <p>{e.scope}</p>
          {!hits && e.changed > 0 && e.changed < e.total && (
            <label>
              <input
                type="checkbox"
                checked={changes}
                onChange={(ev) => only(ev.target.checked)}
              />
              Только различия
            </label>
          )}
          {selected.map((g) => (
            <table key={g.name}>
              <caption>{g.name}</caption>
              <thead>
                <tr>
                  <th scope="col">Остаток</th>
                  <th scope="col">Прежде</th>
                  <th scope="col">С {effective}</th>
                </tr>
              </thead>
              <tbody>
                {g.rows.map((row) => (
                  <tr
                    key={row.band}
                    className={row.changed ? "isDifferent" : ""}
                  >
                    <th scope="row">{row.band}</th>
                    <td>{row.before}</td>
                    <td>
                      {row.changed ? <strong>{row.after}</strong> : row.after}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ))}
        </details>
      )}
      <div className="editionLinks">
        <External href={e.beforeUrl}>Предыдущая редакция</External>
        <External href={e.afterUrl}>{"Редакция с " + effective}</External>
      </div>
    </div>
  );
}
