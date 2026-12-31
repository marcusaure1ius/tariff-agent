"use strict";

const el = (id) => document.getElementById(id);
const manifest = JSON.parse(el("manifest").textContent);
const groups = {
  articles: "Публикации",
  passages: "Фрагменты",
  cards: "Таблицы",
  documents: "Договоры",
  clauses: "Положения",
  pairs: "Пары редакций",
};
const record = (value) =>
  !!value && typeof value === "object" && !Array.isArray(value);
const fields = (obj, keys) => {
  const names = keys.split(" ");
  return (
    record(obj) &&
    Object.keys(obj).length === names.length &&
    names.every((k) => Object.hasOwn(obj, k))
  );
};
const str = (v) => typeof v === "string";
const page = (v) => Number.isSafeInteger(v) && v > 0;
class Problem extends Error {}
function ensure(ok, message) {
  if (!ok) throw new Problem(message);
}

// JSON.parse accepts duplicate names. Walk syntactically valid JSON tokens
// before using the collapsed object. Escaped and plain names are equivalent.
function decode(text) {
  const value = JSON.parse(text);
  const stack = [];
  let last;
  for (const [word] of text.matchAll(
    /"(?:[^"\\]|\\.)*"|[{}[\]:]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g,
  )) {
    if (word[0] === '"') {
      last = word;
      continue;
    }
    if (word === "{" || word === "[") {
      ensure(
        stack.length < 12,
        "Слишком много вложенных полей. Выберите файл с решениями.",
      );
      stack.push(new Set());
    } else if (word === "}" || word === "]") stack.pop();
    else if (word === ":") {
      const key = JSON.parse(last);
      const seen = stack.at(-1);
      ensure(
        !seen.has(key),
        "В файле повторяется поле. Выгрузите ответы ещё раз.",
      );
      seen.add(key);
    } else
      ensure(
        /^-?\d+$/.test(word) && Number.isSafeInteger(Number(word)),
        "Некорректная запись номера или версии.",
      );
  }
  return value;
}
async function fingerprint(value) {
  const bytes = new TextEncoder().encode(value);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}

function rowsOk(item, name) {
  return (
    Array.isArray(item.rows) &&
    item.rows.length > 0 &&
    item.rows.length <= 80 &&
    item.rows.every((r) => {
      if (name === "cards")
        return (
          fields(r, "page term kind rate") &&
          page(r.page) &&
          [r.term, r.kind, r.rate].every(str)
        );
      if (name === "documents")
        return (
          fields(r, "topic page value") &&
          page(r.page) &&
          str(r.topic) &&
          str(r.value)
        );
      return (
        fields(r, "topic leftPage rightPage before after effective") &&
        page(r.leftPage) &&
        page(r.rightPage) &&
        [r.topic, r.before, r.after, r.effective].every(str)
      );
    })
  );
}
function state(item, group, position) {
  const { name } = group;
  if (name === "articles" || name === "passages") {
    if (item === "?") return "pending";
    const pattern = name === "articles" ? /^[01]{5}$/ : /^[0-4]$/;
    return str(item) && pattern.test(item) ? "done" : "bad";
  }
  if (!record(item) || !str(item.note)) return "bad";
  if (name === "clauses") {
    if (
      !fields(item, "choice note") ||
      !Number.isSafeInteger(item.choice) ||
      item.choice < 0 ||
      item.choice >= group.options[position]
    )
      return "bad";
    return item.choice
      ? "done"
      : item.note.trim().length >= 8
        ? "unclear"
        : "bad";
  }
  if (item.mode === "unclear")
    return fields(item, "mode note") && item.note.trim().length >= 8
      ? "unclear"
      : "bad";
  if (name === "pairs") {
    if (item.mode === "same")
      return fields(item, "mode note leftPage rightPage") &&
        page(item.leftPage) &&
        page(item.rightPage)
        ? "done"
        : "bad";
    return item.mode === "changed" &&
      fields(item, "mode rows note") &&
      rowsOk(item, name)
      ? "done"
      : "bad";
  }
  if (
    ![item.period, item.start, item.end, item.boundary].every(str) ||
    !rowsOk(item, name)
  )
    return "bad";
  if (name === "cards")
    return ["grid", "manual"].includes(item.mode) &&
      fields(item, "mode period start end boundary method context rows note") &&
      str(item.method) &&
      str(item.context)
      ? "done"
      : "bad";
  return ["classic", "overnight", "general", "other"].includes(item.mode) &&
    fields(item, "mode period start end boundary rows note")
    ? "done"
    : "bad";
}
async function analyze(file, result) {
  ensure(file.size > 0 && file.size <= 4000000, "Нужен непустой JSON до 4 МБ.");
  const data = decode(
    new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()),
  );
  ensure(
    record(data) &&
      data.version === 1 &&
      str(data.key) &&
      /^[a-f0-9]{64}$/.test(data.key),
    "Неизвестная версия или формат. Выберите файл с решениями.",
  );
  const signature = await fingerprint(data.key);
  const form = manifest.find((m) => m.signature === signature);
  ensure(form, "Форма другой версии или отсутствует в этом списке.");
  result.form = form;
  const detailed = ["rates", "terms"].includes(form.kind);
  ensure(
    detailed || file.size <= 2000000,
    "Для этой формы нужен файл до 2 МБ.",
  );
  ensure(
    fields(
      data,
      detailed ? "version key reviewer answers" : "version key answers",
    ) && record(data.answers),
    "Состав полей не совпадает. Выберите экспорт решений из формы.",
  );
  ensure(
    !detailed ||
      (str(data.reviewer) &&
        /^[A-Za-z0-9][A-Za-z0-9_-]{1,31}$/.test(data.reviewer)),
    "Проверьте код эксперта в форме.",
  );
  const cards = new Map();
  for (const group of form.groups) {
    group.codes.forEach((code, i) => cards.set(code, { group, i }));
  }
  const keys = Object.keys(data.answers);
  ensure(keys.length <= cards.size, "Карточек больше, чем в исходной форме.");
  const found = new Map();
  for (let j = 0; j < keys.length; j += 64) {
    await Promise.all(
      keys.slice(j, j + 64).map(async (key) => {
        ensure(
          new TextEncoder().encode(key).length <= 1024 &&
            !/[\uD800-\uDFFF]/u.test(key),
          "Неверный номер карточки.",
        );
        const code = await fingerprint(data.key + "\0" + key);
        const card = cards.get(code);
        ensure(card && !found.has(code), "В файле есть посторонняя карточка.");
        found.set(code, state(data.answers[key], card.group, card.i));
      }),
    );
  }
  const msgs = {
    bad: "неверный формат",
    missing: "нет ответа",
    pending: "вернуться к вопросу",
    unclear: "недостаточно данных",
  };
  const details = [];
  let done = 0,
    unclear = 0;
  for (const group of form.groups) {
    const counts = Object.fromEntries(Object.keys(msgs).map((k) => [k, []]));
    group.codes.forEach((code, i) => {
      const value = found.get(code) || "missing";
      if (value === "done") done++;
      else {
        counts[value].push(i + 1);
        if (value === "unclear") unclear++;
      }
    });
    for (const [k, items] of Object.entries(counts)) {
      if (!items.length) continue;
      const list = items.slice(0, 8).join(", ") + (items.length > 8 ? "…" : "");
      details.push({
        message:
          groups[group.name] +
          " · " +
          msgs[k] +
          " (" +
          items.length +
          ") · № " +
          list,
        invalid: k === "bad",
      });
    }
  }
  Object.assign(result, {
    details,
    done: done + unclear,
    unclear,
    total: cards.size,
  });
}

function add(parent, tag, content, style) {
  const child = document.createElement(tag);
  if (style) child.className = style;
  if (content) child.textContent = content;
  parent.append(child);
  return child;
}
function display(rows) {
  const results = el("results");
  results.replaceChildren();
  let finished = 0;
  for (const row of rows) {
    const card = add(results, "article");
    const header = add(card, "header");
    add(header, "small", "Файл " + row.n);
    const duplicate =
      row.form && rows.filter((other) => other.form === row.form).length > 1;
    if (row.form) add(card, "h2", row.form.title);
    if (duplicate)
      add(
        card,
        "p",
        "Выбраны несколько файлов одной формы. Оставьте одну версию. Ответы не объединены.",
        "bad",
      );
    if (row.error) {
      add(card, "p", row.error, "bad");
      continue;
    }
    add(header, "strong", "Ответов " + row.done + " из " + row.total);
    if (!duplicate && row.done === row.total) {
      finished++;
      add(
        card,
        "p",
        row.unclear
          ? "Все поля заполнены. Есть решения «Недостаточно данных»."
          : "Ответ есть на каждой карточке.",
        "good",
      );
    } else if (row.done < row.total)
      add(
        card,
        "p",
        "Откройте исходную форму и проверьте эти карточки.",
        "warn",
      );
    if (row.details.length) {
      const list = add(card, "ul");
      for (const detail of row.details)
        add(list, "li", detail.message, detail.invalid ? "bad" : "");
    }
  }
  el("status").textContent =
    "Полностью заполнены " +
    finished +
    " из " +
    rows.length +
    " выбранных файлов.";
}
let generation = 0;
const ready = "Можно выбрать файлы с решениями.";
el("choose").onclick = () => el("files").click();
el("clear").onclick = () => {
  generation++;
  el("files").value = "";
  el("results").replaceChildren();
  el("status").textContent = ready;
  el("clear").disabled = true;
};
el("files").onchange = async (event) => {
  const files = Array.from(event.target.files);
  event.target.value = "";
  if (!files.length) return;
  const id = ++generation;
  el("results").replaceChildren();
  el("clear").disabled = false;
  if (files.length > 20) {
    el("status").textContent = "Выберите не больше 20 файлов за один раз.";
    return;
  }
  const rows = [];
  for (const file of files) {
    const row = { n: rows.length + 1 };
    el("status").textContent =
      "Проверяем файл " + row.n + " из " + files.length + "…";
    try {
      await analyze(file, row);
    } catch (e) {
      row.error =
        e instanceof Problem
          ? e.message
          : "Не удалось прочитать JSON. Выберите исходную выгрузку в UTF-8.";
    }
    if (id !== generation) return;
    rows.push(row);
  }
  display(rows);
};
if (globalThis.crypto?.subtle) {
  el("choose").disabled = false;
  el("status").textContent = ready;
} else
  el("status").textContent =
    "Для проверки откройте локальный файл в современном браузере с поддержкой Web Crypto.";
