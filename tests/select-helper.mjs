import assert from "node:assert/strict";
export async function choose(page, field, choice) {
  const control = page.getByLabel(field, { exact: true });
  await control.click();
  const option = page.getByRole("option", { name: choice, exact: true });
  await option.click();
  await page.locator(".radarOption").first().waitFor({ state: "hidden" });
  await control.filter({ hasText: choice }).waitFor({ timeout: 3500 });
  assert.equal((await control.innerText()).replaceAll("\u00a0", " "), choice);
}
