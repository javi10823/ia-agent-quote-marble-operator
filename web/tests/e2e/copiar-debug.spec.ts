/**
 * Botones de copiar para debug: «Copiar para debug» en los 5 pasos y «Copiar despiece» en el paso 3.
 */
import { expect, test } from "@playwright/test";

const PASOS = ["brief", "contexto", "despiece", "calculo", "pdf"];

for (const paso of PASOS) {
  test(`«Copiar para debug» está en el paso ${paso} y copia texto`, async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto(`/quotes/PRES-2026-018/${paso}`);
    const btn = page.locator('[data-testid="debug-copy-button"]');
    await expect(btn).toBeVisible({ timeout: 10000 });
    await btn.click();
    await expect(btn).toContainText("Copiado", { timeout: 10000 });
    expect((await page.evaluate(() => navigator.clipboard.readText())).length).toBeGreaterThan(50);
  });
}

test("«Copiar despiece» copia la tabla con las 5 piezas y el total", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/quotes/PRES-2026-018/despiece");
  await expect(page.locator('[data-testid="piece-row-R1"]')).toBeVisible({ timeout: 8000 });
  await page.locator('[data-testid="despiece-copy"]').click();
  await expect(page.locator('[data-testid="despiece-copy"]')).toContainText("Copiado");
  const txt = await page.evaluate(() => navigator.clipboard.readText());
  const lines = txt.split("\n");
  expect(lines[0]).toContain("Pieza\tLargo (cm)");
  expect(lines).toHaveLength(7); // encabezado + 5 piezas + total
  expect(lines[6]).toMatch(/^5 piezas · \d+,\d\d m²$/);
});
