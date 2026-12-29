/**
 * E2E del paso 2 — contexto + chat scoped.
 *
 * Cubre los 3 estados visuales (mockups 01 A / 02 B / 03 C),
 * edit mode (Tab/Enter/Esc), chat streaming, persistencia
 * borra-al-cerrar (Master §10 #1) y routing al paso 3.
 */
import { expect, test, type Page } from "@playwright/test";

const QUOTE_URL = "/quotes/PRES-2026-018/contexto";

async function gotoContexto(page: Page) {
  await page.goto(QUOTE_URL);
  await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
}

test("estado A — 12 campos canon visibles, banner pristine", async ({ page }) => {
  await gotoContexto(page);
  await expect(page.locator('[data-testid="context-form"]')).toHaveAttribute("data-state", "A");
  // 12 rows de contexto (11 + Obra / Proyecto)
  const rows = page.locator('[data-testid^="context-row-"]');
  await expect(rows).toHaveCount(12);
  // Cifras canon Cueto-Heredia
  await expect(page.locator('[data-testid="context-value-cliente"]')).toContainText(
    "Cueto-Heredia",
  );
  await expect(page.locator('[data-testid="context-value-material"]')).toContainText("Silestone");
  await expect(page.locator('[data-testid="context-value-tipologia"]')).toContainText("cocina");
  // Banner pristine menciona "Valentina extrajo"
  await expect(page.locator('[data-testid="context-banner"]')).toContainText("Valentina");
});

test("edit mode — click → input con foco, Esc cancela", async ({ page }) => {
  await gotoContexto(page);
  await page.locator('[data-testid="context-value-localidad"]').click();
  const input = page.locator('[data-testid="context-input-localidad"]');
  await expect(input).toBeVisible();
  await expect(input).toBeFocused();
  await input.fill("Palermo · CABA");
  await page.keyboard.press("Escape");
  // Vuelve al value original (Esc revierte)
  await expect(page.locator('[data-testid="context-value-localidad"]')).toContainText("Belgrano");
  // Row sigue sin clase edited
  await expect(page.locator('[data-testid="context-row-localidad"]')).toHaveAttribute(
    "data-edited",
    "false",
  );
});

test("estado A → B — editar 1 campo aplica row-edited + chip EDITADO", async ({ page }) => {
  await gotoContexto(page);
  await page.locator('[data-testid="context-value-localidad"]').click();
  await page.locator('[data-testid="context-input-localidad"]').fill("Palermo · CABA");
  await page.keyboard.press("Enter");
  // Espera al save mock (~150ms + delay)
  await expect(page.locator('[data-testid="context-row-localidad"]')).toHaveAttribute(
    "data-edited",
    "true",
    { timeout: 3000 },
  );
  await expect(page.locator('[data-testid="origin-chip-localidad"]')).toContainText("EDITADO");
  await expect(page.locator('[data-testid="edit-icon-localidad"]')).toBeVisible();
  // Form cambia a estado B
  await expect(page.locator('[data-testid="context-form"]')).toHaveAttribute("data-state", "B");
  // Banner se vuelve muted con copy distinto
  await expect(page.locator('[data-testid="context-banner"]')).toContainText("Editaste 1 campo");
});

test("obra / proyecto — chip SUGERIDO; editar → EDITADO; vacío no cambia", async ({ page }) => {
  await gotoContexto(page);
  await expect(page.locator('[data-testid="origin-chip-project"]')).toHaveText("SUGERIDO");
  // Vacío → no cambia
  await page.locator('[data-testid="context-value-project"]').click();
  await page.locator('[data-testid="context-input-project"]').fill("");
  await page.keyboard.press("Enter");
  await expect(page.locator('[data-testid="context-row-project"]')).toHaveAttribute(
    "data-edited",
    "false",
  );
  await expect(page.locator('[data-testid="origin-chip-project"]')).toHaveText("SUGERIDO");
  // Editar → EDITADO
  await page.locator('[data-testid="context-value-project"]').click();
  await page.locator('[data-testid="context-input-project"]').fill("Cocina Belgrano");
  await page.keyboard.press("Enter");
  await expect(page.locator('[data-testid="context-row-project"]')).toHaveAttribute(
    "data-edited",
    "true",
    { timeout: 3000 },
  );
  await expect(page.locator('[data-testid="origin-chip-project"]')).toHaveText("EDITADO");
});

test("chat panel — abrir, enviar, recibir streaming, cerrar borra mensajes", async ({ page }) => {
  await gotoContexto(page);
  // Panel cerrado al inicio
  await expect(page.locator('[data-testid="chat-panel"]')).not.toBeVisible();
  // Abrir
  await page.locator('[data-testid="open-chat"]').click();
  await expect(page.locator('[data-testid="chat-panel"]')).toBeVisible();
  await expect(page.locator('[data-testid="chat-empty"]')).toBeVisible();

  // Enviar mensaje
  await page.locator('[data-testid="chat-input"]').fill("¿Por qué pusiste anafe?");
  await page.locator('[data-testid="chat-send"]').click();

  // User message visible
  await expect(page.locator('[data-testid="chat-msg-user"]').first()).toContainText("anafe");
  // Valentina responde — esperar al menos un chunk de texto
  const valentina = page.locator('[data-testid="chat-msg-valentina"]').first();
  await expect(valentina).toBeVisible();
  // Esperar a que termine el stream (panel-state vuelve a "open")
  await expect(page.locator('[data-testid="chat-panel"]')).toHaveAttribute(
    "data-panel-state",
    "open",
    { timeout: 10000 },
  );
  await expect(valentina).toContainText(/plano|símbolo|mesada/);

  // Cerrar panel
  await page.locator('[data-testid="chat-close"]').click();
  await expect(page.locator('[data-testid="chat-panel"]')).not.toBeVisible();

  // Reabrir → mensajes vacíos (Master §10 #1)
  await page.locator('[data-testid="open-chat"]').click();
  await expect(page.locator('[data-testid="chat-empty"]')).toBeVisible();
  await expect(page.locator('[data-testid="chat-msg-user"]')).toHaveCount(0);
});

test("chat — sugerencia rápida envía pregunta", async ({ page }) => {
  await gotoContexto(page);
  await page.locator('[data-testid="open-chat"]').click();
  await page.locator('[data-testid="chat-suggestion"]').first().click();
  await expect(page.locator('[data-testid="chat-msg-user"]').first()).toContainText("pedido original");
});

test("confirm — click navega a /quotes/PRES-2026-018/despiece", async ({ page }) => {
  await gotoContexto(page);
  await page.locator('[data-testid="confirm-context"]').click();
  await page.waitForURL("**/quotes/PRES-2026-018/despiece");
  await expect(page.locator(".stepper")).toHaveAttribute("data-current-step", "despiece");
});

test("pileta y zócalo sin decir — se preguntan como los demás y no deja seguir hasta contestarlos", async ({
  page,
}) => {
  await page.goto("/quotes/PRES-2026-018-ZOCALO/contexto");
  await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
  await expect(page.locator('[data-testid="context-falta-zocalo"]')).toBeVisible();
  await expect(page.locator('[data-testid="context-falta-pileta"]')).toBeVisible();
  await expect(page.locator('[data-testid="confirm-context"]')).toBeDisabled();
  await page.locator('[data-testid="context-falta-pileta-integrada"]').click();
  await expect(page.locator('[data-testid="context-falta-pileta"]')).toHaveCount(0);
  await expect(page.locator('[data-testid="confirm-context"]')).toBeDisabled();
  await page.locator('[data-testid="context-falta-zocalo-no-lleva"]').click();
  await expect(page.locator('[data-testid="confirm-context"]')).toBeEnabled();
  await page.locator('[data-testid="confirm-context"]').click();
  await page.waitForURL("**/quotes/PRES-2026-018-ZOCALO/despiece");
});

test("cocina y baño — pileta y zócalo se preguntan por ambiente y recién entonces deja seguir", async ({
  page,
}) => {
  await page.goto("/quotes/PRES-2026-018-AMBIENTES/contexto");
  await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
  await expect(page.locator('[data-testid="context-ambiente-cocina"]')).toBeVisible();
  await expect(page.locator('[data-testid="context-ambiente-bano"]')).toBeVisible();
  // No aparece la pregunta global: se contesta una vez por ambiente.
  await expect(page.locator('[data-testid="context-falta-pileta"]')).toHaveCount(0);
  const confirm = page.locator('[data-testid="confirm-context"]');
  await expect(confirm).toBeDisabled();
  await page.locator('[data-testid="context-falta-pileta-cocina-empotrada"]').click();
  await page.locator('[data-testid="context-falta-zocalo-cocina-no-lleva"]').click();
  // Con la cocina contestada y el baño sin contestar todavía no deja seguir.
  await expect(confirm).toBeDisabled();
  await page.locator('[data-testid="context-falta-pileta-bano-de-apoyo"]').click();
  await expect(confirm).toBeDisabled();
  await page.locator('[data-testid="context-falta-zocalo-bano-s-5-cm"]').click();
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await page.waitForURL("**/quotes/PRES-2026-018-AMBIENTES/despiece");
});

test("faltan datos — pide SOLO los que el brief y el plano no dieron y no deja seguir hasta completarlos", async ({
  page,
}) => {
  await page.goto("/quotes/PRES-2026-018-FALTAN/contexto");
  await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
  // Lo inferido (cliente, obra) NO se vuelve a pedir; lo que faltó (material, localidad, anafe) sí.
  await expect(page.locator('[data-testid="context-missing"]')).toBeVisible();
  await expect(page.locator('[data-testid="context-falta-cliente"]')).toHaveCount(0);
  await expect(page.locator('[data-testid="context-falta-project"]')).toHaveCount(0);
  for (const f of ["material", "localidad", "anafe"]) {
    await expect(page.locator(`[data-testid="context-falta-${f}"]`)).toBeVisible();
  }
  const confirm = page.locator('[data-testid="confirm-context"]');
  await expect(confirm).toBeDisabled();
  await expect(page.locator('[data-testid="context-confirm-reason"]')).toContainText(
    "Material, Localidad, Anafe",
  );

  // Se completan de a uno y el motivo se achica.
  await page.locator('[data-testid="context-falta-input-material"]').fill("Silestone Blanco Norte");
  await page.locator('[data-testid="context-falta-save-material"]').click();
  await expect(page.locator('[data-testid="context-falta-material"]')).toHaveCount(0);
  await page.locator('[data-testid="context-falta-input-localidad"]').fill("Rosario");
  await page.locator('[data-testid="context-falta-save-localidad"]').click();
  await expect(page.locator('[data-testid="context-falta-localidad"]')).toHaveCount(0);
  await page.locator('[data-testid="context-falta-anafe-no"]').click();
  await expect(page.locator('[data-testid="context-missing"]')).toHaveCount(0);
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await page.waitForURL("**/quotes/PRES-2026-018-FALTAN/despiece");
});

test("contexto completo — no muestra ningún bloque de faltantes", async ({ page }) => {
  await gotoContexto(page);
  await expect(page.locator('[data-testid="context-missing"]')).toHaveCount(0);
  await expect(page.locator('[data-testid="confirm-context"]')).toBeEnabled();
});

test("lista de materiales — se agrega uno del catálogo tocando la sugerencia y se puede quitar", async ({ page }) => {
  await gotoContexto(page);
  const box = page.locator('[data-testid="materiales-extra"]');
  await expect(box).toBeVisible();
  await expect(box.locator('[data-testid="material-principal"]')).toContainText("Silestone");
  await box.locator('[data-testid="material-extra-input"]').fill("paloma");
  await box.locator('[data-testid="material-sugerido"]').first().click();
  await expect(box.locator('[data-testid="material-extra-item"]')).toHaveCount(1);
  await expect(box.locator('[data-testid="material-extra-item"]')).toContainText("PALOMA");
  // Lo escrito sin elegir de la lista no se agrega.
  await box.locator('[data-testid="material-extra-input"]').fill("cuarzo con brillitos");
  await expect(box.locator('[data-testid="material-extra-item"]')).toHaveCount(1);
  await box.locator('[data-testid="material-extra-quitar"]').click();
  await expect(box.locator('[data-testid="material-extra-item"]')).toHaveCount(0);
});

test("varios ambientes — lo contestado sigue a la vista, no hay «Pileta —» y se recuerda al recargar", async ({ page }) => {
  await page.goto("/quotes/PRES-2026-018-AMBIENTES/contexto");
  const cocina = page.locator('[data-testid="context-ambiente-cocina"]');
  const bano = page.locator('[data-testid="context-ambiente-bano"]');
  await expect(page.locator('[data-testid="context-ambiente-estado-cocina"]')).toContainText("falta");
  await page.locator('[data-testid="context-falta-pileta-cocina-empotrada"]').click();
  await page.locator('[data-testid="context-falta-zocalo-cocina-no-lleva"]').click();
  await page.locator('[data-testid="context-falta-pileta-bano-de-apoyo"]').click();
  await page.locator('[data-testid="context-falta-zocalo-bano-s-5-cm"]').click();
  // Todo contestado: las tarjetas siguen ahí, con lo elegido marcado y el estado «completo».
  await expect(cocina).toBeVisible();
  await expect(page.locator('[data-testid="context-ambiente-estado-cocina"]')).toContainText("completo");
  await expect(page.locator('[data-testid="context-ambiente-estado-bano"]')).toContainText("completo");
  await expect(page.locator('[data-testid="context-falta-pileta-cocina-empotrada"]')).toHaveAttribute("aria-pressed", "true");
  await expect(bano.locator('[aria-pressed="true"]')).toHaveCount(2);
  // La tabla de abajo ya no tiene filas globales de pileta/zócalo que queden en «—».
  await expect(page.locator('[data-testid="context-ambientes"]')).toBeVisible();
  await expect(page.getByText("tipo + origen")).toHaveCount(0);
  // Cada respuesta dice de dónde salió y la tabla de abajo ya no repite la tipología.
  await expect(page.locator('[data-testid="context-origen-pileta-cocina"]')).toHaveText("elegido por vos");
  await expect(page.getByText("cocina, baño, mesa, etc.")).toHaveCount(0);
  await expect(page.getByText("Para todo el presupuesto")).toBeVisible();
  // Recargar no las pierde.
  await page.reload();
  await expect(page.locator('[data-testid="context-ambiente-estado-cocina"]')).toContainText("completo");
  await expect(page.locator('[data-testid="context-falta-pileta-cocina-empotrada"]')).toHaveAttribute("aria-pressed", "true");
});


test("material — va en su bloque arriba de los ambientes y el ambiguo se elige ahí", async ({ page }) => {
  await page.goto("/quotes/PRES-2026-018-MATAMBIGUO/contexto");
  const material = page.locator('[data-testid="context-material"]');
  const ambientes = page.locator('[data-testid="context-ambientes"]');
  await expect(material).toBeVisible();
  // El bloque del material está arriba de los ambientes.
  const yM = (await material.boundingBox())!.y;
  const yA = (await ambientes.boundingBox())!.y;
  expect(yM).toBeLessThan(yA);
  await expect(material).toContainText("vale para todos los ambientes");
  // Pregunta el material ambiguo con sus candidatos, ahí mismo y no en el cuadro amarillo.
  await expect(material.locator('[data-testid="context-falta-material"]')).toBeVisible();
  await expect(page.locator('[data-testid="context-missing"] [data-testid="context-falta-material"]')).toHaveCount(0);
  await expect(material.getByRole("button", { name: "GRANITO BLANCO DALLAS", exact: true })).toBeVisible();
  // Elegido el material, el bloque pasa a mostrarlo (con «Agregar otro material»), sin «+ candidatos» duplicados.
  await material.getByRole("button", { name: "GRANITO BLANCO DELICATUS", exact: true }).click();
  await expect(material.locator('[data-testid="material-principal"]')).toContainText("DELICATUS");
  await expect(material.locator('[data-testid="material-candidato"]')).toHaveCount(0);
});

test("lista de presupuestos del pedido — A, B, C, D con el actual marcado y los extras como nuevos", async ({ page }) => {
  await page.goto("/quotes/PRES-2026-018-MATAMBIGUO/contexto");
  const lista = page.locator('[data-testid="presupuestos-pedido"]');
  await expect(lista).toBeVisible();
  await expect(lista).toContainText("Presupuestos que vas a generar (4)");
  for (const l of ["A", "B", "C", "D"]) await expect(lista.locator(`[data-testid="presupuesto-${l}"]`)).toBeVisible();
  await expect(lista.locator('[data-testid="presupuesto-A"]')).toHaveAttribute("aria-current", "true");
  await expect(lista.locator('[data-testid="presupuesto-A"]')).toContainText("estás editando este");
  await expect(lista.locator('[data-testid="presupuesto-C"]')).toContainText("Vanitory opción 1");
  await expect(lista.locator('[data-testid="presupuesto-C"]')).toContainText("calculado");
  await expect(lista.locator('[data-testid="presupuesto-abrir-B"]')).toBeVisible();
  await expect(lista.locator('[data-testid="presupuesto-abrir-A"]')).toHaveCount(0);
  // Está debajo de los ambientes.
  const yL = (await lista.boundingBox())!.y;
  const yA = (await page.locator('[data-testid="context-ambientes"]').boundingBox())!.y;
  expect(yL).toBeGreaterThan(yA);
  // Un material extra aparece como presupuesto nuevo (E), que se crea al confirmar.
  const material = page.locator('[data-testid="context-material"]');
  await material.getByRole("button", { name: "GRANITO BLANCO DELICATUS", exact: true }).click();
  await material.locator('[data-testid="material-extra-input"]').fill("paloma");
  await material.locator('[data-testid="material-sugerido"]').first().click();
  await expect(lista).toContainText("Presupuestos que vas a generar (5)");
  await expect(lista.locator('[data-testid="presupuesto-E"]')).toContainText("se crea al confirmar");
});

test("pedido de varios presupuestos — el botón ofrece seguir con el siguiente pendiente", async ({ page }) => {
  await page.goto("/quotes/PRES-2026-018-MATAMBIGUO/contexto");
  const material = page.locator('[data-testid="context-material"]');
  await material.getByRole("button", { name: "GRANITO BLANCO DELICATUS", exact: true }).click();
  await page.locator('[data-testid="context-falta-pileta-cocina-empotrada"]').click();
  await page.locator('[data-testid="context-falta-zocalo-cocina-no-lleva"]').click();
  await page.locator('[data-testid="context-falta-pileta-bano-de-apoyo"]').click();
  await page.locator('[data-testid="context-falta-zocalo-bano-s-5-cm"]').click();
  const sig = page.locator('[data-testid="confirm-context-siguiente"]');
  // El presupuesto A está en edición; el siguiente sin calcular es el B.
  await expect(sig).toContainText("seguir con el B");
});

test("un pedido de un solo presupuesto no ofrece «seguir con el siguiente»", async ({ page }) => {
  await page.goto("/quotes/PRES-2026-018/contexto");
  await expect(page.locator('[data-testid="confirm-context"]')).toBeVisible();
  await expect(page.locator('[data-testid="confirm-context-siguiente"]')).toHaveCount(0);
});

test("celular — los botones de confirmar quedan uno debajo del otro, a lo ancho y de 44 px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/quotes/PRES-2026-018-MATAMBIGUO/contexto");
  const a = page.locator('[data-testid="confirm-context"]');
  const b = page.locator('[data-testid="confirm-context-siguiente"]');
  await expect(b).toBeVisible();
  const ba = (await a.boundingBox())!;
  const bb = (await b.boundingBox())!;
  expect(bb.y).toBeGreaterThan(ba.y + ba.height - 1);
  expect(ba.width).toBeGreaterThan(300);
  expect(ba.height).toBeGreaterThanOrEqual(44);
  expect(bb.height).toBeGreaterThanOrEqual(44);
  const sw = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(sw).toBeLessThanOrEqual(390);
});
