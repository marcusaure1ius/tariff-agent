import assert from "node:assert/strict";
import { offlineFixture } from "./offline-fixture.mjs";
await offlineFixture(
  "tests/overnight-minimum-example.jsx",
  [320, 390, 768, 1440],
  async (page, width) => {
    const panel = page.getByRole("region", {
      name: "Минимальная сумма овернайта",
    });
    await panel.waitFor();
    assert.equal(await panel.locator("article").count(), 2);
    assert.equal(await panel.locator(".priorText p").innerText(), "750 тыс. ₽");
    assert.equal(
      await panel.locator(".currentText p").innerText(),
      "950 тыс. ₽",
    );
    const quotes = panel.locator("pre");
    assert.equal(await quotes.first().isVisible(), false);
    await panel.locator("summary").focus();
    await page.keyboard.press("Enter");
    await quotes.last().waitFor();
    assert.equal(await quotes.count(), 2);
    assert.match(await quotes.last().innerText(), /более 12 млн/);
    assert.ok(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <= window.innerWidth + 1 &&
          Array.from(document.querySelectorAll("pre,article")).every(
            (e) => e.scrollWidth <= e.clientWidth + 1,
          ),
      ),
      String(width),
    );
    const button = panel.getByRole("button", { name: /Лимиты от.*18:30/ });
    await button.focus();
    await page.keyboard.press("Enter");
    await panel.getByText("Идёт сверка разделов.").waitFor();
    assert.equal(await page.locator("output").textContent(), "first-edition");
    assert.equal(await panel.locator("article,pre,details").count(), 0);
  },
);
