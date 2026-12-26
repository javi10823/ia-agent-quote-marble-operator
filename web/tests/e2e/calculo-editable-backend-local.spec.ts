/**
 * Smoke e2e · corrección a mano del cálculo (paso 4) contra el backend REAL local.
 *
 * Gated: solo corre con E2E_LOCAL_BACKEND=1 (+ NEXT_PUBLIC_API_URL apuntando a la API local, nunca a
 * producción). El CI por defecto lo saltea. Receta en docs/calculo-editable-local.md.
 *
 *   E2E_LOCAL_BACKEND=1 E2E_QUOTE_ID=<id> E2E_USER=<u> E2E_PASS=<p> NEXT_PUBLIC_API_URL=http://localhost:8001 \
 *     npx playwright test calculo-editable-backend-local
 *
 * El presupuesto sembrado debe ser residencial, calculado y tener una línea «Colocación».
 */
import { expect, test } from "@playwright/test";

const QID = process.env.E2E_QUOTE_ID ?? "";
test.skip(
  process.env.E2E_LOCAL_BACKEND !== "1" || !process.env.NEXT_PUBLIC_API_URL || !QID,
  "requiere E2E_LOCAL_BACKEND=1, E2E_QUOTE_ID y NEXT_PUBLIC_API_URL (API local)",
);
test.skip(
  !/^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/.test(process.env.NEXT_PUBLIC_API_URL ?? ""),
  "solo contra la API local (localhost / 127.0.0.1), nunca producción",
);

test("editar precio, deshacer todo: el total visible y la API coinciden", async ({ page }) => {
  await page.goto("/login");
  await page.getByPlaceholder("tu usuario").fill(process.env.E2E_USER ?? "");
  await page.getByPlaceholder("••••••••").fill(process.env.E2E_PASS ?? "");
  await page.getByRole("button", { name: "Entrar" }).click();
  await page.waitForURL("**/", { timeout: 15_000 });

  await page.goto(`/quotes/${QID}/calculo`);
  const banner = page.getByText(/✓ Calculado/).first();
  await expect(banner).toBeVisible({ timeout: 15_000 });
  const before = await banner.innerText();

  await page.getByRole("button", { name: "Editar líneas" }).click();
  const price = page.getByRole("textbox", { name: /Precio unitario · Colocación/ });
  await price.fill("123456");
  await price.press("Enter");
  await expect(page.getByText("1 línea editada")).toBeVisible();
  await expect(banner).not.toHaveText(before);

  // omitir el motivo y deshacer todo: vuelve exactamente al total calculado
  await page.getByRole("button", { name: "Omitir" }).click();
  await page.getByRole("button", { name: "Volver todo al valor calculado" }).click();
  await expect(banner).toHaveText(before);
  await expect(page.getByText("líneas editadas")).toHaveCount(0);
});
