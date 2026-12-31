import React from "react";
import { ArrowRight } from "lucide-react";
import { External, dayLabel, useApp, money, Logo } from "./ui";
import { fileTarget } from "./Evidence";
import "./changeNotes.css";
import { BandEdits } from "./FeeBands";

export function ChangeEvidence({ note, showAction = true }) {
  if (!note) return null;
  return (
    <div className="changeEvidence">
      <p>{note.impact}</p>
      {showAction && (
        <p className={note.warning ? "checkWarning" : "checkNext"}>
          {note.action}
        </p>
      )}
      <EditionLinks note={note} />
    </div>
  );
}

export function focusRows(db) {
  return (db.history || [])
    .filter(
      (r) =>
        r.analysis &&
        (r.start >= db.today || r.date?.slice(0, 10) === db.today),
    )
    .sort(
      (a, b) =>
        Number(!!b.attention) - Number(!!a.attention) ||
        Number(a.start > db.today) - Number(b.start > db.today) ||
        (a.start > db.today
          ? a.start.localeCompare(b.start)
          : b.start.localeCompare(a.start)),
    )
    .slice(0, 3);
}

export function DailyFindings({ items }) {
  const { bankName, db, show, go } = useApp();
  if (!items.length) return null;
  return (
    <section className="card daily dailyFindings">
      <div className="spread">
        <h2>На что обратить внимание</h2>
        <button className="link" onClick={() => go("history")}>
          Все изменения <ArrowRight size={15} />
        </button>
      </div>
      {items.map((r) => {
        const regions = r.areas?.map((a) => a.region).join(", ") || r.region;
        const watched = db.alerts?.some(
          (a) => a.type === "rate" && a.eventKey === r.eventKey,
        );
        const timing =
          r.start > db.today
            ? "Изменится с "
            : r.start === db.today
              ? "Вступило в силу сегодня, "
              : "Изменение от ";
        return (
          <article key={r.eventKey}>
            <div className="spread">
              <div className="flex">
                <Logo bank={r.bank} />
                <b>
                  {bankName(r.bank)} · {r.plan}
                </b>
                {watched && (
                  <button
                    className="link"
                    onClick={() => go("knowledge")}
                    aria-label={"Настроить подписку на " + bankName(r.bank)}
                  >
                    По подписке
                  </button>
                )}
              </div>
              <small>
                {timing}
                {dayLabel(r.start)}
              </small>
            </div>
            <button
              className="findingRate"
              onClick={() => show({ type: "rate", row: r })}
            >
              {db.services[r.service]?.[0] || r.service}
              {r.bandChanges?.length ? (
                <BandEdits row={r} />
              ) : (
                <strong>
                  {r.amount === r.before
                    ? r.kind
                    : money(r.before, r.service, r.unit) +
                      " → " +
                      money(r.amount, r.service, r.unit)}
                </strong>
              )}
            </button>
            <small>
              {[r.analysis.scope, regions].filter(Boolean).join(" · ")}
            </small>
            <ChangeEvidence note={r.analysis} />
          </article>
        );
      })}
    </section>
  );
}

export function EditionLinks({ note }) {
  if (!note) return null;
  return (
    <span className="changeEditions">
      {[note.before, note.after].map((d, i) => (
        <External key={i} href={fileTarget(d.doc, d.loc)}>
          {[
            (i ? "Новая" : "Прежняя") + " редакция",
            d.cell || d.loc,
            d.amendment?.loc,
          ]
            .filter(Boolean)
            .join(" · ")}
        </External>
      ))}
    </span>
  );
}

export function isNewTransition(item) {
  return (
    item?.newTransition === true &&
    ["change", "scheduled"].includes(item.kind) &&
    !!item.analysis?.before?.doc &&
    !!item.analysis?.after?.doc &&
    !item.warning &&
    !item.analysis.warning
  );
}

export function TransitionIntro({ item, hideDate = false }) {
  if (!isNewTransition(item)) return null;
  return (
    <span className="newRko">
      <span className="rsDiscovery">Новое для задания</span>
      {item.addedRegions?.length > 0 && (
        <span>Регионы · {item.addedRegions.join(", ")}</span>
      )}
      {!hideDate && item.effective && (
        <span>
          Дата начала · {dayLabel(item.effective + "T12:00:00+03:00")}
        </span>
      )}
    </span>
  );
}
