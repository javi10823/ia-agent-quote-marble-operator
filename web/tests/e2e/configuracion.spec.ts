/**
 * E2E /configuracion · Sprint 4 sub-PR 22.2.a config-ui-page.
 *
 * Cubre 6 defaults editables + diff modal + responsive + bug fix
 * zócalo prod. Fixtures con shape REAL del config.json (lección #60).
 */
import { expect, test } from "@playwright/test";

test.describe("Configuración · render base", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("topbar 'Configuración' + form con 6 fields renderizados", async ({ page }) => {
    await page.goto("/configuracion");
    await expect(page.locator('[data-testid="configuracion-page"]')).toBeVisible();
    await expect(page.locator(".topbar .crumbs .now")).toContainText("Configuración");
    await expect(page.locator('[data-testid="config-form"]')).toBeVisible();
    for (const key of [
      "default_zocalo_height",
      "default_alzada_height",
      "default_faldon_height",
      "default_depth",
      "forma_pago",
      "colocacion_particulares",
      "sin_pileta_cobra_agujero",
    ]) {
      await expect(page.locator(`[data-testid="config-row-${key}"]`)).toBeVisible();
    }
  });

  test("zócalo arranca en 0.05 (BUG PROD FIX 7→5cm · master Regla 10)", async ({ page }) => {
    await page.goto("/configuracion");
    const input = page.locator('[data-testid="config-input-default_zocalo_height"]');
    await expect(input).toHaveValue("0.05");
    await expect(page.locator('[data-testid="config-helper-default_zocalo_height"]')).toContainText(
      "5cm",
    );
  });

  test("faldón arranca en 0.05 y el helper dice '5cm' (regla del taller 11/12)", async ({
    page,
  }) => {
    await page.goto("/configuracion");
    await expect(page.locator('[data-testid="config-input-default_faldon_height"]')).toHaveValue(
      "0.05",
    );
    await expect(page.locator('[data-testid="config-helper-default_faldon_height"]')).toContainText(
      "5cm",
    );
  });

  test("helper de alzada muestra '60cm'", async ({ page }) => {
    await page.goto("/configuracion");
    await expect(page.locator('[data-testid="config-helper-default_alzada_height"]')).toContainText(
      "60cm",
    );
  });
});

test.describe("Configuración · edición y diff modal", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("sin cambios · botón Guardar disabled", async ({ page }) => {
    await page.goto("/configuracion");
    await expect(page.locator('[data-testid="config-form"]')).toBeVisible();
    await expect(page.locator('[data-testid="config-save"]')).toBeDisabled();
  });

  test("cambio en zócalo habilita Guardar y abre diff modal con antes/después", async ({
    page,
  }) => {
    await page.goto("/configuracion");
    const input = page.locator('[data-testid="config-input-default_zocalo_height"]');
    await input.fill("0.06");
    const save = page.locator('[data-testid="config-save"]');
    await expect(save).toBeEnabled();
    await save.click();
    await expect(page.locator('[data-testid="config-diff-modal"]')).toBeVisible();
    const row = page.locator('[data-testid="diff-row-Alto de zócalo (m)"]');
    await expect(row).toContainText("0.05 m");
    await expect(row).toContainText("0.06 m");
  });

  test("confirmar persiste + badge 'Guardado' visible + modal cierra", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-input-forma_pago"]').fill("Contado / Transferencia");
    await page.locator('[data-testid="config-save"]').click();
    await page.locator('[data-testid="config-modal-confirm"]').click();
    await expect(page.locator('[data-testid="config-diff-modal"]')).toBeHidden();
    const badge = page.locator('[data-testid="config-saved-badge"]');
    await expect(badge).toBeVisible();
    await expect(badge).toContainText("Guardado");
    await expect(badge).toContainText("puede tardar unos segundos en producción");
  });

  test("Descartar restaura valores originales", async ({ page }) => {
    await page.goto("/configuracion");
    const zocalo = page.locator('[data-testid="config-input-default_zocalo_height"]');
    await zocalo.fill("0.08");
    await page.locator('[data-testid="config-reset"]').click();
    await expect(zocalo).toHaveValue("0.05");
    await expect(page.locator('[data-testid="config-save"]')).toBeDisabled();
  });
});

test.describe("Configuración · responsive mobile", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("grid 1 col en mobile + form visible", async ({ page }) => {
    await page.goto("/configuracion");
    await expect(page.locator('[data-testid="config-form"]')).toBeVisible();
    // Sub-PR 22.2.a.III: ahora hay múltiples `.config-fields-grid` (uno
    // por sección abierta · mesada + operativos default-open). `.first()`
    // evita strict-mode violation.
    const grid = page.locator(".config-fields-grid").first();
    const cols = await grid.evaluate(
      (el) => getComputedStyle(el).gridTemplateColumns.split(" ").length,
    );
    expect(cols).toBe(1);
  });
});

/* ─────────────────────────────────────────────────────────────────────
 * Sub-PR 22.2.a.III · expansion config-ui · descuentos + costing
 * ─────────────────────────────────────────────────────────────────── */

test.describe("Configuración · accordion · secciones nuevas", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("sección Descuentos arranca colapsada (collapsed default)", async ({ page }) => {
    await page.goto("/configuracion");
    const section = page.locator('[data-testid="config-section-descuentos"]');
    await expect(section).toBeVisible();
    await expect(section).toHaveAttribute("data-open", "false");
    // Fields NO visibles hasta expandir
    await expect(
      page.locator('[data-testid="config-row-discount_imported_percentage"]'),
    ).toBeHidden();
  });

  test("expandir Descuentos muestra 5 fields", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-section-toggle-descuentos"]').click();
    for (const key of [
      "discount_imported_percentage",
      "discount_national_percentage",
      "discount_building_percentage",
      "discount_building_min_m2_threshold",
      "discount_min_m2_threshold",
    ]) {
      await expect(page.locator(`[data-testid="config-row-${key}"]`)).toBeVisible();
    }
  });

  test("validation range descuento importado (0-50) muestra error + bloquea Guardar", async ({
    page,
  }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-section-toggle-descuentos"]').click();
    const input = page.locator('[data-testid="config-input-discount_imported_percentage"]');
    await input.fill("75");
    await expect(
      page.locator('[data-testid="config-error-discount_imported_percentage"]'),
    ).toBeVisible();
    await expect(page.locator('[data-testid="config-save"]')).toBeDisabled();
    // Volver al rango → desaparece error
    await input.fill("6");
    await expect(
      page.locator('[data-testid="config-error-discount_imported_percentage"]'),
    ).toBeHidden();
    await expect(page.locator('[data-testid="config-save"]')).toBeEnabled();
  });

  test("lista de materiales: se edita con comas, el diff la muestra y no se puede dejar vacía", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-section-toggle-materiales"]').click();
    const input = page.locator('[data-testid="config-input-materiales_merma_media_placa"]');
    await expect(input).toHaveValue("silestone");
    await input.fill("silestone, granito");
    await expect(page.locator('[data-testid="config-save"]')).toBeEnabled();
    await page.locator('[data-testid="config-save"]').click();
    await expect(page.getByText("silestone, granito")).toBeVisible(); // diff modal: valor nuevo
    await page.keyboard.press("Escape");
    await input.fill("");
    await expect(page.locator('[data-testid="config-save"]')).toBeDisabled();
  });

  test("sección Costing arranca colapsada", async ({ page }) => {
    await page.goto("/configuracion");
    const section = page.locator('[data-testid="config-section-costing"]');
    await expect(section).toBeVisible();
    await expect(section).toHaveAttribute("data-open", "false");
  });

  test("validation range merma (0-10) bloquea Guardar fuera de rango", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-section-toggle-costing"]').click();
    const input = page.locator('[data-testid="config-input-merma_small_piece_threshold_m2"]');
    await input.fill("15");
    await expect(
      page.locator('[data-testid="config-error-merma_small_piece_threshold_m2"]'),
    ).toBeVisible();
    await expect(page.locator('[data-testid="config-save"]')).toBeDisabled();
  });

  test("accordion mantiene estado al toggle independiente por sección", async ({ page }) => {
    await page.goto("/configuracion");
    const descuentos = page.locator('[data-testid="config-section-descuentos"]');
    const costing = page.locator('[data-testid="config-section-costing"]');
    await page.locator('[data-testid="config-section-toggle-descuentos"]').click();
    await expect(descuentos).toHaveAttribute("data-open", "true");
    await expect(costing).toHaveAttribute("data-open", "false");
    await page.locator('[data-testid="config-section-toggle-costing"]').click();
    await expect(descuentos).toHaveAttribute("data-open", "true");
    await expect(costing).toHaveAttribute("data-open", "true");
    // Cerrar descuentos · costing sigue abierta
    await page.locator('[data-testid="config-section-toggle-descuentos"]').click();
    await expect(descuentos).toHaveAttribute("data-open", "false");
    await expect(costing).toHaveAttribute("data-open", "true");
  });

  test("diff modal muestra solo cambios cross-section", async ({ page }) => {
    await page.goto("/configuracion");
    // Cambio en mesada (siempre visible)
    await page.locator('[data-testid="config-input-default_zocalo_height"]').fill("0.06");
    // Cambio en costing (expandir primero)
    await page.locator('[data-testid="config-section-toggle-costing"]').click();
    await page.locator('[data-testid="config-input-merma_small_piece_threshold_m2"]').fill("2");
    await page.locator('[data-testid="config-save"]').click();
    const modal = page.locator('[data-testid="config-diff-modal"]');
    await expect(modal).toBeVisible();
    await expect(modal).toContainText("Alto de zócalo (m)");
    await expect(modal).toContainText("Umbral merma (m²)");
    // NO debe mostrar fields que no cambiaron
    await expect(modal).not.toContainText("Forma de pago default");
  });

  test("helper text del descuento explica acoplamiento arquitecto+cantidad", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-section-toggle-descuentos"]').click();
    await expect(
      page.locator('[data-testid="config-helper-discount_imported_percentage"]'),
    ).toContainText(/arquitecto/i);
    await expect(
      page.locator('[data-testid="config-helper-discount_imported_percentage"]'),
    ).toContainText(/cantidad/i);
    await expect(
      page.locator('[data-testid="config-helper-discount_national_percentage"]'),
    ).toContainText(/arquitecto/i);
  });
});

test.describe("Configuración · vigía: lo que dicen tus presupuestos", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("el bloque de solo lectura se ve dentro de la sección del vigía", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-section-toggle-vigia"]').click();
    const bloque = page.locator('[data-testid="vigia-calibracion"]');
    await expect(bloque).toBeVisible();
    await expect(bloque).toContainText("Lo que dicen tus presupuestos");
    await expect(page.locator('[data-testid="vigia-calibracion-tabla"]')).toBeVisible();
    // cocina con datos: rango sugerido y % con aviso
    const cocina = page.locator('[data-testid="vigia-calibracion-fila-cocina"]');
    await expect(cocina).toContainText("41");
    await expect(cocina).toContainText("1,50 a 8,00 m²");
    await expect(cocina).toContainText("2,10 a 6,90 m²");
    await expect(cocina).toContainText("2,4 %");
    // con pocos datos no se sugiere nada
    await expect(page.locator('[data-testid="vigia-calibracion-sugerido-bano"]')).toHaveText("Pocos datos todavía");
    await expect(page.locator('[data-testid="vigia-calibracion-sugerido-lavadero"]')).toHaveText("Pocos datos todavía");
    // solo lectura: sin botones de aplicar, y el selector de meses mide al menos 44 px
    await expect(bloque.getByRole("button")).toHaveCount(0);
    const caja = await page.locator('[data-testid="vigia-calibracion-meses"]').boundingBox();
    expect(caja!.height).toBeGreaterThanOrEqual(44);
    if (process.env.VIGIA_CAPTURA) await bloque.screenshot({ path: process.env.VIGIA_CAPTURA });
  });

  test("cerrada la sección no se pide nada ni se muestra el bloque", async ({ page }) => {
    await page.goto("/configuracion");
    await expect(page.locator('[data-testid="config-form"]')).toBeVisible();
    await expect(page.locator('[data-testid="vigia-calibracion"]')).toHaveCount(0);
  });
});

test.describe("Configuración · pestaña «Datos de la IA»", () => {
  test.use({ viewport: { width: 1440, height: 1300 } });

  test("se ve el semáforo, la tabla por mes, los motivos y el botón de descarga", async ({ page }) => {
    await page.goto("/configuracion");
    await page.locator('[data-testid="config-tab-datos_ia"]').click();
    const pestana = page.locator('[data-testid="datos-ia"]');
    await expect(pestana).toBeVisible();
    await expect(page.locator('[data-testid="datos-ia-veredicto"]')).toHaveText("Todavía no conviene");
    await expect(page.locator('[data-testid="datos-ia-condicion-0"]')).toContainText("Hay 67 presupuestos verificados y hacen falta 400");
    await expect(page.locator('[data-testid="datos-ia-tabla"]')).toBeVisible();
    const nov = page.locator('[data-testid="datos-ia-fila-2026-11"]');
    await expect(nov).toContainText("noviembre 2026");
    await expect(nov).toContainText("24,6 %");
    await expect(page.locator('[data-testid="datos-ia-fila-2026-10"]')).toContainText("no cuenta");
    await expect(page.locator('[data-testid="datos-ia-motivos"]')).toContainText("Medida mal leída: 38");
    // descarga: link a planos=no; la casilla lo pasa a planos=si; todo mide al menos 44 px
    const boton = page.locator('[data-testid="datos-ia-descargar"]');
    await expect(boton).toContainText("Descargar datos (anonimizados)");
    await expect(boton).toHaveAttribute("href", /\/api\/admin\/casos\/export\?planos=no$/);
    await page.locator('[data-testid="datos-ia-con-planos"]').check();
    await expect(boton).toHaveAttribute("href", /\/api\/admin\/casos\/export\?planos=si$/);
    expect((await boton.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    expect((await page.locator('[data-testid="config-tab-datos_ia"]').boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await page.locator('[data-testid="datos-ia-con-planos"]').uncheck();
    if (process.env.DATOS_IA_CAPTURA) await page.screenshot({ path: process.env.DATOS_IA_CAPTURA, fullPage: true });
  });
});
