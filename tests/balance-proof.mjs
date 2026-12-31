import assert from "node:assert/strict";
import test from "node:test";
import { assertAlfaEvidence, assertUbrCatalogue } from "./balance-grid.mjs";

const paths = Array.from(
  { length: 8 },
  (_, i) => "/api/file/" + String(i).padStart(32, "0") + "#page=" + (47 + i),
);

for (const tax of [true, false]) {
  test(
    "Сопоставление сборников и всех цитат · " + (tax ? "копилка" : "счёт"),
    () => {
      const cases = paths.map((path, i) => {
        const n = (tax ? 4 : 2) + Number(i === 0);
        return {
          files: [path],
          passages: Array.from({ length: n }, () => [path]),
          total: n + 1,
        };
      });
      assertAlfaEvidence(paths, [...cases].reverse(), tax);
      for (const change of [
        (g) => g[0].files.pop(),
        (g) => g[0].files.push(paths[1]),
        (g) => g[1].passages[1].pop(),
        (g) => g[2].passages[0].push(paths[2]),
        (g) => g[0].passages.pop(),
        (g) => (g[5].passages[0][0] = paths[2]),
        (g) => (g[1].passages[0][0] = paths[1] + "1"),
        (g) => g[4].total++,
        (g) => (g[3] = g[7]),
        (g) => (g[6].files[0] = "https://example.org"),
      ]) {
        const changed = structuredClone(cases);
        change(changed);
        assert.throws(
          () => assertAlfaEvidence(paths, changed, tax),
          assert.AssertionError,
        );
      }
    },
  );
}

test("Нельзя подтверждать акцию только по прошлой версии страницы или объявлять её закрытой", () => {
  const common = {
    bank: "ubrr",
    url: "https://www.ubrr.ru/dlya-biznesa/depozity",
  };
  const old = {
    ...common,
    id: "a".repeat(32),
    active: false,
    text: "айДепозит\nСвои в прибыли\n12,65%",
    last: "2026-12-30T12:00:00Z",
  };
  const latest = {
    ...common,
    id: "b".repeat(32),
    active: true,
    text: "айДепозит",
    last: "2026-12-31T12:00:00Z",
    previous: old.id,
    previousUnavailable: false,
    addressChanged: false,
    clipped: true,
  };
  const title = "айДепозит · таблица";
  assertUbrCatalogue(old, latest, title);
  for (const change of [
    { previous: null },
    { previousUnavailable: true },
    { url: "https://example.org" },
    { active: false },
    { text: "" },
    { text: old.text },
    { addressChanged: true },
    { last: old.last },
  ]) {
    assert.throws(
      () => assertUbrCatalogue(old, { ...latest, ...change }, title),
      assert.AssertionError,
    );
  }
  for (const bad of [
    "Свои в прибыли",
    "12,65%",
    "12.65 %",
    "Акция завершена",
    "Акция отменена",
  ]) {
    assert.throws(
      () => assertUbrCatalogue(old, latest, title + " · " + bad),
      assert.AssertionError,
    );
  }
  assert.throws(
    () => assertUbrCatalogue({ ...old, text: title }, latest, title),
    assert.AssertionError,
  );
});
