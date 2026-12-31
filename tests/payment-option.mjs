import assert from "node:assert/strict";

// UI contract only. The complete published fee ladder is checked separately
// against the reviewed PDF, without shipping that PDF in the public fixtures.
export async function checkPaymentOption(page) {
  const endpoint = "**/api/scenario";
  await page.route(endpoint, (route) => {
    const profile = route.request().postDataJSON();
    const n = profile.payments;
    const transfers = Math.max(n - 5, 0) * 129;
    const shared = {
      monthly: 0,
      credit: 0,
      free: 5,
      price: 129,
      transfers,
      total: transfers,
      evidence: [
        {
          doc: "main",
          date: "2026-12-15",
          loc: "Стр. 1",
          url: "/api/file/main#page=1",
        },
      ],
    };
    const option = {
      13: { limit: 13, fee: 540, extra: 0, cost: 540, difference: 492 },
      201: { limit: 200, fee: 4090, extra: 1, cost: 4219, difference: 21065 },
    }[n];
    return route.fulfill({
      json: {
        profile,
        plans: ["Базовый"],
        base: { ...shared, bank: "alfa", plan: "Базовый" },
        offers: [
          {
            ...shared,
            bank: "sber",
            plan: "Бизнес Прайм",
            delta: 0,
            paymentOption: option && {
              ...option,
              baseline: transfers,
              payments: n,
              included: 5,
              extraPrice: 129,
              scope: "Только платежи",
            },
          },
        ],
      },
    });
  });
  await page.setViewportSize({ width: 1280, height: 890 });
  await page.locator('a[href="#matrix"]').click();
  const field = page.getByLabel("Внешние платежи, шт.");
  const sber = page.locator('.offer[data-bank="sber"]');
  const option = sber.locator(".paymentOption");
  const fees = async () =>
    (await option.locator("dd").allTextContents()).map((t) =>
      Number(t.replace(/[^0-9]/g, "")),
    );
  await field.fill("13");
  await sber.filter({ hasText: /1\s032/ }).waitFor();
  await sber.locator(".offerGrid").click();
  await option.waitFor();
  assert.deepEqual(await fees(), [1032, 540, 492]);
  await page.setViewportSize({ width: 320, height: 810 });
  assert(
    await option.evaluate(
      (e) =>
        e.clientWidth >= 180 &&
        e.scrollWidth <= e.clientWidth + 1 &&
        e.getBoundingClientRect().right <= innerWidth,
    ),
  );
  await field.clear();
  await page.locator(".scenario").getByRole("alert").waitFor();
  assert.equal(await sber.count(), 0);
  await field.fill("201");
  await option.filter({ hasText: /4\s219/ }).waitFor();
  assert.deepEqual(await fees(), [25284, 4219, 21065]);
  await field.fill("5");
  await sber.locator(".offerDetail").filter({ hasText: "5 из 5" }).waitFor();
  assert.equal(await option.count(), 0);
  await page
    .locator(".scenario")
    .getByRole("button", { name: "Сбросить" })
    .click();
  await sber.locator('button[aria-expanded="false"]').waitFor();
  await page.unroute(endpoint);
}
