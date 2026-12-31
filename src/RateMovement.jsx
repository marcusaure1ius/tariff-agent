import React from "react";
import { External } from "./ui";
import { fileTarget } from "./Evidence";
import "./rateMovement.css";

function proof(x) {
  return (
    typeof x?.doc === "string" &&
    /^[0-9a-f]{32}$/u.test(x.doc) &&
    typeof x.location === "string" &&
    typeof x.value === "string" &&
    !!x.value.trim()
  );
}

export function isRateChange(item) {
  const x = item?.rateChange;
  if (item?.kind !== "rate" || item.warning || !item.url || !proof(x?.after))
    return false;
  return x.kind === "new"
    ? x.before === null
    : proof(x.before) &&
        ((x.kind === "price" && x.before.value !== x.after.value) ||
          (x.kind === "terms" && x.before.value === x.after.value));
}

function Edition({ data, previous }) {
  const link = previous ? "Прежнее условие" : "Текущее условие";
  return (
    <span className="rateProof">
      <span>{previous ? "Было" : "Сейчас"}</span>
      <strong>{data.value}</strong>
      <External href={fileTarget(data.doc, data.location)}>
        {[link, data.location].filter(Boolean).join(" · ")}
      </External>
    </span>
  );
}

export function RateText({ item }) {
  if (!isRateChange(item)) return item.text;
  const { before, after, kind } = item.rateChange;
  const suffix = " · " + after.value;
  const description = item.text.endsWith(suffix)
    ? item.text.slice(0, -suffix.length)
    : item.text;
  return (
    <span className="rateMovement">
      <span>{description}</span>
      <span className="rsDiscovery">
        {kind === "new"
          ? "Впервые в задании"
          : kind === "terms"
            ? "Ставка прежняя, условия изменились"
            : "Ставка изменилась"}
      </span>
      <span className="rateProofs">
        {before && <Edition data={before} previous />}
        <Edition data={after} />
      </span>
    </span>
  );
}
