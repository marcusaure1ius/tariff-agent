// Build only the synthetic fixture and run it in an offline browser.
import { build } from "vite";
import { chromium } from "playwright";
import assert from "node:assert/strict";
import { resolve } from "node:path";
export async function offlineFixture(entry, widths, verify) {
  const result = await build({
    configFile: false,
    define: { "process.env.NODE_ENV": JSON.stringify("production") },
    logLevel: "error",
    publicDir: false,
    build: {
      write: false,
      lib: {
        entry: resolve(entry),
        name: "Office",
        formats: ["iife"],
      },
    },
  });
  const output = (Array.isArray(result) ? result : [result]).flatMap(
    (res) => res.output,
  );
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM,
    headless: true,
  });
  try {
    for (const width of widths) {
      const ctx = await browser.newContext({
        viewport: { width, height: 860 },
        offline: true,
      });
      const page = await ctx.newPage();
      page.setDefaultTimeout(1800);
      const issues = [];
      page.on("pageerror", (e) => {
        console.log(e.message);
        issues.push(e.message);
      });
      page.on("request", (req) =>
        issues.push("network: " + req.url().slice(0, 30)),
      );
      await page.setContent(
        '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="connect-src \'none\';img-src data:;font-src data:;"></head><body><div id="root"></div></body></html>',
      );
      for (const e of output)
        if (e.fileName.endsWith(".css"))
          await page.addStyleTag({ content: e.source });
      await page.addScriptTag({
        content: output.find((e) => e.type === "chunk").code,
      });

      await verify(page, width);
      assert.deepEqual(issues, []);
      console.log(entry, width, "passed without network");
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
}
