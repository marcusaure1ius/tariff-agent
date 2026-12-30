// Group only rows the backend proved economically equal. The UI also needs
// identical references and comparison results before showing a single price.
export function foldAreas(rows, zones = []) {
  const sourceZone = new Map();
  for (const z of zones) {
    if (z.sources.length < 2) continue;
    for (const item of z.sources)
      sourceZone.set(item.id, [z.sources[0].id, item]);
  }
  const output = [];
  const grouped = new Map();
  for (const row of rows) {
    const match = sourceZone.get(row.id);
    if (
      !match ||
      row.candidate ||
      row.alternatives?.length ||
      row.ruling ||
      !row.doc ||
      row.warning ||
      row.approved === false
    ) {
      output.push(row);
      continue;
    }
    const [zone, source] = match;
    const key = JSON.stringify([
      zone,
      row.doc,
      row.loc,
      row.delta,
      row.cell,
      row.selectionReason,
      row.packagePrice?.section,
      row.quote,
    ]);
    if (!grouped.has(key)) {
      const lead = { ...row, areas: [] };
      grouped.set(key, lead);
      output.push(lead);
    }
    grouped.get(key).areas.push(source);
  }
  return output;
}

export function regionLabel(row) {
  const places = row.areas || [];
  if (places.length < 2) return row.region || "";
  if (places.length <= 3) return places.map((x) => x.region).join(", ");
  return places[0].region + " и ещё " + (places.length - 1);
}

export function restoreEvidence(data) {
  if (!data?.clauses) return data;
  const { clauses, ...out } = data;
  function expand(row) {
    if (!Object.hasOwn(row, "clauseRef")) return row;
    const { clauseRef, ...item } = row;
    if (!Number.isInteger(clauseRef) || clauseRef < 0 || !clauses[clauseRef]) {
      throw Error("Часть условий не загрузилась. Обновите страницу.");
    }
    return { ...clauses[clauseRef], ...item };
  }
  out.rows = data.rows.map(expand);
  if (data.docs)
    out.docs = data.docs.map((d) => ({ ...d, rows: d.rows.map(expand) }));
  return out;
}
