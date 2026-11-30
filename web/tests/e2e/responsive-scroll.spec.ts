/**
 * Entre 1024 y 1180 px las reglas de escritorio (página a alto fijo) y las responsive se pisaban y
 * ninguna pantalla del presupuesto podía scrollear (medido en producción el 30/11).
 */
import { expect, test } from "@playwright/test";

for (const width of [1030, 1100, 1180, 700, 390]) {
  test(`la pantalla scrollea a ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 600 });
    await page.goto("/quotes/PRES-2026-018/contexto");
    await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
    const scrolled = await page.evaluate(() => {
      window.scrollTo(0, 200);
      return window.scrollY;
    });
    expect(scrolled).toBeGreaterThan(0);
    // Nada se sale por el costado.
    const overflowX = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflowX).toBeLessThanOrEqual(1);
  });
}
