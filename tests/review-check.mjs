import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright";

// Render through the same builder. Nothing here opens an issued form, a real
// review file, the application, an account or a browser profile.
const build = String.raw`
from qa import review_check as check
from qa.expert_index import FORMS
forms=[]
fixture={"first":0,"topics":1,"ubrr":2,"vtb":3,"rates":4,"terms":5,"bspb":6}
assert set(fixture)==set(FORMS)
for kind, (_, _, _, group, title, _) in FORMS.items():
    n=fixture[kind]
    data={"key":format(n,"064x"),group:[{"id":"A"},{"id":"B"}]}
    names=[group]
    if kind=="terms":
        data.update(clauses=[dict(id="C",kind="k")],pairs=[dict(id="D")],choices={"k":["unclear","yes"]})
        names+=["clauses","pairs"]
    forms.append(check.manifest_item(kind,title,data,names))
print(check.render(forms))
`;
const html = execFileSync(".venv/bin/python", ["-c", build], {
  encoding: "utf8",
});
const temp = await mkdtemp(path.join(os.tmpdir(), "radar-check-"));
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || undefined,
});
const reviewer = "SecretReviewer04";
const note = "private-answer-921 <img src=x onerror=alert(9)>";
const key = (n) => n.toString(16).padStart(64, "0");
const packet = (n, answers) => ({
  key: key(n),
  version: 1,
  answers,
  ...(n === 4 || n === 5 ? { reviewer } : {}),
});
const summary = packet(0, { A: "00000", B: "01001" });
const rate = {
  mode: "manual",
  period: "0",
  start: "",
  end: "",
  boundary: "",
  note,
  rows: [{ page: 2, term: "год", kind: "1", rate: "—" }],
  context: "Год",
  method: "1",
};
const doc = {
  mode: "classic",
  period: "0",
  start: "",
  end: "",
  boundary: "",
  note,
  rows: [{ page: 1, topic: "1", value: "заключение" }],
};
const pair = { mode: "same", note, leftPage: 1, rightPage: 1 };
const split = {
  mode: "changed",
  note,
  rows: [
    {
      topic: "0",
      leftPage: 1,
      rightPage: 1,
      before: "1",
      after: "2",
      effective: "",
    },
  ],
};
const term = packet(5, {
  A: doc,
  B: { ...doc, mode: "overnight" },
  C: { choice: 1, note },
  D: pair,
});
const rates = packet(4, { A: rate, B: { ...rate, mode: "grid" } });
const ok = [
  summary,
  packet(1, { A: "11000", B: "00001" }),
  packet(2, { A: "0", B: "3" }),
  packet(3, { A: "2", B: "4" }),
  rates,
  term,
  packet(6, { A: "0", B: "4" }),
];
const payload = (obj) => ({
  name: "private-filename.json",
  mimeType: "application/json",
  buffer: Buffer.isBuffer(obj)
    ? obj
    : Buffer.from(typeof obj === "string" ? obj : JSON.stringify(obj)),
});
try {
  const filename = path.join(temp, "verify.html");
  await writeFile(filename, html);
  for (const width of [1440, 390, 320]) {
    const context = await browser.newContext({
      viewport: { width, height: 900 },
      offline: true,
      locale: "ru-RU",
    });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    page.on("request", (req) => {
      if (!req.url().startsWith("file:"))
        errors.push("unexpected network request");
    });
    await page.goto(pathToFileURL(filename).href);
    const status = page.locator("#status");
    const results = page.locator("#results");
    const pick = page.locator("#choose");
    const clear = page.locator("#clear");
    assert.ok(await pick.isEnabled());
    assert.ok(await clear.isDisabled());
    const read = async (...files) => {
      await page.locator("#files").setInputFiles(files.map(payload));
      await page.waitForFunction(() =>
        document.querySelector("#status").textContent.startsWith("Полностью"),
      );
      const block = await results.innerText();
      assert.equal(await page.locator("article").count(), files.length);
      assert.doesNotMatch(block, /SecretReviewer|private-|<img|000000000000/);
      assert.equal(await page.locator("img").count(), 0);
      assert.equal(await page.locator("#files").inputValue(), "");
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
        true,
      );
      return block;
    };
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      pick.click(),
    ]);
    assert.ok(chooser.isMultiple());
    await chooser.setFiles([]);
    const full = await read(...ok);
    assert.match(await status.innerText(), /7 из 7/);
    assert.match(full, /ВБ Банк · условия/);
    assert.match(full, /Санкт-Петербург/);
    assert.equal((full.match(/Ответ есть/g) || []).length, 7);
    const short = await read(
      packet(0, { B: "?" }),
      packet(2, { A: "5", B: "0" }),
      packet(3, {}),
      packet(5, { A: doc, B: doc, C: { choice: 2, note }, D: split }),
    );
    assert.match(short, /вернуться к вопросу \(1\) · № 2/);
    assert.match(short, /нет ответа \(1\) · № 1/);
    assert.match(short, /неверный формат \(1\) · № 1/);
    assert.match(short, /нет ответа \(2\) · № 1, 2/);
    assert.match(short, /Положения · неверный формат/);
    assert.match(await status.innerText(), /0 из 4/);
    const unclear = { mode: "unclear", note };
    const flagged = await read(
      packet(4, { A: rate, B: unclear }),
      packet(5, { ...term.answers, C: { choice: 0, note }, D: split }),
    );
    assert.equal((flagged.match(/недостаточно данных/g) || []).length, 2);
    assert.match(await status.innerText(), /2 из 2/);
    const conflicts = await read(
      summary,
      summary,
      { ...rates, reviewer: "<" },
      { ...term, draft: true },
      packet(7, {}),
    );
    assert.match(await status.innerText(), /0 из 5/);
    assert.equal((conflicts.match(/не объединены/g) || []).length, 2);
    assert.match(conflicts, /код эксперта/);
    assert.match(conflicts, /Состав полей/);
    assert.match(conflicts, /другой версии/);

    const dup = JSON.stringify(summary).replace(
      '"A":',
      '"\\u0041":"00000","A":',
    );
    const incorrect = await read(
      dup,
      '{"bad":1,"bad":2}',
      packet(1, { outside: "01001" }),
      { ...summary, version: 2 },
      Buffer.from([0xff]),
      JSON.stringify(summary).replace('"version":1', '"version":1.0'),
      "[]",
      Buffer.from([]),
      JSON.parse(
        '{"key":"' + key(2) + '","version":1,"answers":{"__proto__":1}}',
      ),
    );
    assert.equal((incorrect.match(/повторяется поле/g) || []).length, 2);
    assert.match(incorrect, /посторонняя карточка/);
    assert.match(incorrect, /Неизвестная версия/);
    assert.match(incorrect, /Неверн|Некорректная запись/);
    assert.match(incorrect, /UTF-8/);
    assert.match(await status.innerText(), /0 из 9/);
    const badRows = await read(
      packet(4, { A: { ...rate, rows: [] }, B: { ...rate, extra: "x" } }),
      packet(5, {
        ...term.answers,
        C: { choice: "1", note },
        D: { ...split, rows: [{}] },
      }),
    );
    assert.equal((badRows.match(/неверный формат/g) || []).length, 3);
    if (width === 1440) {
      const bounds = await read(
        Buffer.alloc(4000001),
        JSON.stringify(summary) + " ".repeat(2000001),
      );
      assert.match(bounds, /до 4 МБ/);
      assert.match(bounds, /до 2 МБ/);
      await page
        .locator("#files")
        .setInputFiles(Array.from({ length: 21 }, () => payload(summary)));
      assert.match(await status.innerText(), /не больше 20/);
      assert.equal(await results.innerText(), "");
    }
    await read(summary);
    await clear.click();
    assert.equal(await results.innerText(), "");
    assert.ok(await clear.isDisabled());
    assert.equal(
      await page.evaluate(() => localStorage.length + sessionStorage.length),
      0,
    );
    // Clear while a file read is in flight. A late result must stay invisible.
    await page.evaluate((sample) => {
      const input = document.getElementById("files");
      const transfer = new DataTransfer();
      transfer.items.add(new File([JSON.stringify(sample)], "example.json"));
      input.files = transfer.files;
      const task = input.onchange({ target: input });
      document.getElementById("clear").click();
      return task;
    }, summary);
    assert.equal(await results.innerText(), "");
    await page.reload();
    assert.equal(await results.innerText(), "");
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log(
    "Offline answer files · 7 forms · 3 widths · version, duplicates, fields, privacy and reset OK",
  );
} finally {
  await browser.close();
  await rm(temp, { recursive: true, force: true });
}
