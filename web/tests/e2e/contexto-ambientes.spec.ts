/**
 * Paso 2 por ambiente (vista nueva) contra los mocks:
 *   PEDIDO-JAVI-TEST  → caso real: cocina + isla propia + baño vanitory
 *   PEDIDO-6-AMB      → obra de 6 ambientes
 *   PRES-2026-017     → pedido «viejo»: la pantalla de siempre
 */
import { expect, test, type Page } from "@playwright/test";

const JAVI = "/quotes/PEDIDO-JAVI-TEST/contexto";
const GRANDE = "/quotes/PEDIDO-6-AMB/contexto";

async function listo(page: Page, url: string) {
  await page.goto(url);
  await expect(page.getByTestId("paso-contexto")).toBeVisible();
}

test.describe("qué pantalla se muestra", () => {
  test("pedido viejo (GET dice vista:vieja): la pantalla de siempre", async ({ page }) => {
    await page.goto("/quotes/PRES-2026-017/contexto");
    await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
    await expect(page.getByTestId("context-view")).toHaveAttribute("data-vista", "vieja");
    await expect(page.getByTestId("paso-contexto")).toHaveCount(0);
    await expect(page.locator('[data-testid="context-value-cliente"]')).toContainText("Pereyra");
  });

  test("llave apagada: la pantalla de siempre aunque el backend ofrezca la nueva", async ({ page }) => {
    await page.goto("/quotes/PEDIDO-LLAVE-OFF/contexto");
    await expect(page.locator('[data-testid="context-form"]')).toBeVisible();
    await expect(page.getByTestId("paso-contexto")).toHaveCount(0);
  });

  test("si falla la carga: aviso con Reintentar, nunca el formulario viejo", async ({ page }) => {
    await page.goto("/quotes/PEDIDO-GET-FALLA/contexto");
    await expect(page.getByTestId("pedido-error")).toBeVisible();
    await expect(page.locator('[data-testid="context-form"]')).toHaveCount(0);
    await page.getByTestId("pedido-reintentar").click();
    await expect(page.getByTestId("paso-contexto")).toBeVisible();
    await expect(page.getByTestId("pedido-error")).toHaveCount(0);
  });

  test("vista nueva con la llave prendida", async ({ page }) => {
    await listo(page, JAVI);
    await expect(page.getByTestId("context-view")).toHaveAttribute("data-vista", "ambientes");
    await expect(page.locator('[data-testid="context-form"]')).toHaveCount(0);
  });
});

test.describe("caso real «Javi test»", () => {
  test("riel: Cocina, Isla (mismo presupuesto) y Baño, con letras y pendientes", async ({ page }) => {
    await listo(page, JAVI);
    const riel = page.getByTestId("riel-ambientes");
    await expect(riel.getByTestId("riel-cocina")).toContainText("A");
    await expect(riel.getByTestId("riel-cocina")).toContainText("B");
    await expect(page.getByTestId("riel-comparte-isla")).toHaveText(/mismo presupuesto que Cocina/);
    await expect(riel.getByTestId("riel-bano")).toContainText("Baño · vanitory");
    await expect(riel.getByTestId("riel-bano")).toContainText("C");
    await expect(riel.getByTestId("riel-bano")).toContainText("D");
    await expect(page.getByTestId("riel-estado-cocina")).toContainText("por resolver");
    await expect(page.getByTestId("resumen-pedido")).toContainText("3 ambientes · 4 presupuestos");
  });

  test("Anterior / Siguiente recorren los ambientes hasta «Revisar y generar»", async ({ page }) => {
    await listo(page, JAVI);
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "cocina");
    await expect(page.getByTestId("amb-anterior")).toHaveCount(0);
    await page.getByTestId("amb-siguiente").click();
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "isla");
    await expect(page).toHaveURL(/amb=isla/);
    await page.getByTestId("amb-siguiente").click();
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "bano");
    await page.getByTestId("amb-siguiente").click();
    await expect(page.getByTestId("revisar-y-generar")).toBeVisible();
    await expect(page).toHaveURL(/amb=revisar/);
    await page.getByTestId("amb-anterior").click();
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "bano");
  });

  test("la isla muestra las mismas letras y no deja editar materiales", async ({ page }) => {
    await listo(page, JAVI + "?amb=isla");
    await expect(page.getByTestId("comparte-con")).toContainText("Mismo presupuesto que Cocina");
    await expect(page.getByTestId("agregar-material")).toHaveCount(0);
    await expect(page.getByTestId("duda-isla.pileta")).toBeVisible();
  });

  test("responder una duda baja los pendientes", async ({ page }) => {
    await listo(page, JAVI);
    const antes = await page.getByTestId("riel-total").innerText();
    expect(antes).toMatch(/\d+ por resolver/);
    await page.getByTestId("opcion-cocina.pileta-Empotrada").click();
    await expect(page.getByTestId("duda-cocina.pileta")).toHaveAttribute("data-respondida", "true");
    await expect(page.getByTestId("opcion-cocina.pileta-Empotrada")).toHaveAttribute("aria-pressed", "true");
    expect(await page.getByTestId("riel-total").innerText()).not.toBe(antes);
  });

  test("material amarillo: elegir uno del catálogo lo deja en regla", async ({ page }) => {
    await listo(page, JAVI);
    const b = page.getByTestId("material-B");
    await expect(b).toHaveAttribute("data-estado", "elegir");
    await page.getByTestId("elegir-B").getByRole("button", { name: /Usar GRANITO BLANCO CEARÁ/ }).click();
    await expect(page.getByTestId("material-B")).toHaveAttribute("data-estado", "ok");
    await expect(page.getByTestId("material-B")).toContainText("GRANITO BLANCO CEARÁ");
  });

  test("un material en amarillo cuenta como pendiente aunque las dudas estén respondidas", async ({ page }) => {
    await listo(page, JAVI);
    for (const servicio of ["pileta", "anafe", "borde"]) {
      await page.getByTestId(`duda-cocina.${servicio}`).getByRole("button").first().click();
    }
    await expect(page.getByTestId("dudas-estado")).toHaveText("1 por resolver"); // solo el «Granito Blanco»
    await expect(page.getByTestId("riel-estado-cocina")).toContainText("1 por resolver");
    await page.getByTestId("riel-revisar").click();
    await expect(page.getByTestId("confirmar-pedido")).toBeDisabled();
  });

  test("baño: «Falta la medida» se carga con largo × ancho", async ({ page }) => {
    await listo(page, JAVI + "?amb=bano");
    await expect(page.getByTestId("pieza")).toContainText("Falta la medida");
    await page.getByTestId("cargar-medida").click();
    await page.getByLabel(/Largo de Vanitory/).fill("1,40");
    await page.getByLabel(/Ancho de Vanitory/).fill("0,50");
    await page.getByRole("button", { name: "Guardar medida" }).click();
    await expect(page.getByTestId("pieza")).toContainText("1,40 × 0,50 m");
    await expect(page.getByTestId("pieza")).not.toContainText("Falta la medida");
  });

  test("agregar material: uno que no está en el catálogo ofrece opciones; uno válido se suma", async ({ page }) => {
    await listo(page, JAVI);
    await page.getByTestId("agregar-material").click();
    await page.getByLabel("Material a agregar").fill("Marmol inventado");
    await page.getByLabel("Material a agregar").press("Enter");
    await expect(page.getByTestId("aviso-material")).toContainText("no está en el catálogo");
    await page.getByLabel("Material a agregar").fill("GRANITO GRIS MARA");
    await page.getByLabel("Material a agregar").press("Enter");
    await expect(page.getByTestId("material-C")).toContainText("GRANITO GRIS MARA");
    await expect(page.getByTestId("resumen-pedido")).toContainText("5 presupuestos");
  });

  test("quitar un material no toca a los demás", async ({ page }) => {
    await listo(page, JAVI);
    await page.getByTestId("quitar-B").click();
    await expect(page.getByTestId("resumen-pedido")).toContainText("3 presupuestos");
    await expect(page.getByTestId("material-B")).toHaveCount(0);
    // Era el único que quedaba con A: ahora A no se puede quitar (último del ambiente).
    await expect(page.getByTestId("quitar-A")).toBeDisabled();
    // El baño no se tocó: sus dos materiales siguen (con letras corridas).
    await expect(page.getByTestId("riel-bano")).toContainText("B");
    await expect(page.getByTestId("riel-bano")).toContainText("C");
    await expect(page.getByTestId("riel-estado-bano")).toContainText("por resolver");
  });

  test("«Completar» lleva al ambiente con pendientes y confirmar se habilita en 0", async ({ page }) => {
    await listo(page, JAVI + "?amb=revisar");
    const confirmar = page.getByTestId("confirmar-pedido");
    await expect(confirmar).toBeDisabled();
    await expect(page.getByTestId("confirmar-porque")).toContainText("Faltan");
    await page.getByTestId("completar-C").click();
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "bano");
    await expect(page).toHaveURL(/amb=bano/);

    // Resolver todo: cocina, isla y baño.
    await page.getByTestId("cargar-medida").click();
    await page.getByLabel(/Largo de Vanitory/).fill("1,4");
    await page.getByLabel(/Ancho de Vanitory/).fill("0,5");
    await page.getByRole("button", { name: "Guardar medida" }).click();
    for (const servicio of ["pileta", "zocalo", "borde"]) {
      await page.getByTestId(`duda-bano.${servicio}`).getByRole("button").first().click();
    }
    for (const l of ["C", "D"]) {
      await page.getByTestId(`elegir-${l}`).getByRole("button", { name: /^Usar / }).first().click();
    }
    await page.getByTestId("amb-anterior").click(); // isla
    for (const servicio of ["pileta", "anafe", "borde"]) {
      await page.getByTestId(`duda-isla.${servicio}`).getByRole("button").first().click();
    }
    await page.getByTestId("amb-anterior").click(); // cocina
    for (const servicio of ["pileta", "anafe", "borde"]) {
      await page.getByTestId(`duda-cocina.${servicio}`).getByRole("button").first().click();
    }
    await page.getByTestId("elegir-B").getByRole("button", { name: /^Usar / }).first().click();
    await expect(page.getByTestId("riel-total")).toHaveText("todo listo");

    await page.getByTestId("riel-revisar").click();
    await expect(confirmar).toBeEnabled();
    await expect(page.getByTestId("confirmar-porque")).toHaveCount(0);
  });

  test("datos generales: obra «Javi test - Rosario» con su origen, y se edita", async ({ page }) => {
    await listo(page, JAVI);
    const obra = page.getByTestId("dato-obra");
    await expect(obra).toContainText("Javi test - Rosario");
    await expect(page.getByTestId("dato-obra-nota")).toContainText("cliente + localidad");
    await expect(page.getByTestId("dato-contacto")).toContainText("Sin dato");
    // Cambiar la localidad rearma la obra (sigue siendo cliente + localidad).
    await page.getByTestId("dato-localidad-valor").click();
    await page.getByLabel("Localidad").fill("Funes");
    await page.getByLabel("Localidad").press("Enter");
    await expect(obra).toContainText("Javi test - Funes");
    // Editarla a mano cambia el origen.
    await page.getByTestId("dato-obra-valor").click();
    await page.getByLabel("Obra (título del PDF)").fill("Casa Pérez");
    await page.getByLabel("Obra (título del PDF)").press("Enter");
    await expect(obra).toContainText("Casa Pérez");
    await expect(page.getByTestId("dato-obra-nota")).toContainText("a mano");
  });
});

test.describe("confirmar", () => {
  test("con 6 ambientes completos: avance «Confirmando N de M» y pasa al despiece", async ({ page }) => {
    test.setTimeout(90_000);
    await listo(page, GRANDE);
    // Completar todo: cada ambiente, primera opción de cada duda.
    const claves = ["cocina", "isla", "bano-principal", "bano-visitas", "lavadero", "quincho"];
    for (let i = 0; i < 6; i++) {
      const panel = page.getByTestId("ambiente-panel");
      await expect(panel).toHaveAttribute("data-ambiente", claves[i]);
      const dudas = panel.locator("[data-testid^='duda-']");
      const cant = await dudas.count();
      for (let d = 0; d < cant; d++) await dudas.nth(d).getByRole("button").first().click();
      if (await panel.getByTestId("cargar-medida").count()) {
        await panel.getByTestId("cargar-medida").click();
        await page.getByLabel(/Largo de/).fill("1,2");
        await page.getByLabel(/Ancho de/).fill("0,5");
        await page.getByRole("button", { name: "Guardar medida" }).click();
        await expect(panel.getByTestId("cargar-medida")).toHaveCount(0);
      }
      await page.getByTestId("amb-siguiente").click();
    }
    await expect(page.getByTestId("revisar-y-generar")).toBeVisible();
    await expect(page.getByTestId("confirmar-pedido")).toBeEnabled();
    await page.getByTestId("confirmar-pedido").click();
    await expect(page.getByTestId("confirmando")).toContainText(/Confirmando \d de 6/);
    await page.waitForURL(/\/quotes\/[^/]+\/despiece/, { timeout: 15_000 });
  });

  test("confirmar con pendientes no se puede", async ({ page }) => {
    await listo(page, GRANDE + "?amb=revisar");
    await expect(page.getByTestId("confirmar-pedido")).toBeDisabled();
  });
});

test.describe("hit targets ≥ 44 px", () => {
  test("opciones de dudas, quitar material y filas del riel", async ({ page }) => {
    await listo(page, JAVI);
    const altos: number[] = [];
    for (const loc of [
      page.getByTestId("duda-cocina.pileta").getByRole("button"),
      page.getByTestId("quitar-A").and(page.locator("button")),
      page.getByTestId("riel-ambientes").getByRole("button"),
      page.getByTestId("agregar-material"),
      page.getByTestId("amb-siguiente"),
    ]) {
      const c = await loc.count();
      expect(c).toBeGreaterThan(0);
      for (let i = 0; i < c; i++) {
        const box = await loc.nth(i).boundingBox();
        expect(box).not.toBeNull();
        altos.push(box!.height);
        expect(box!.height).toBeGreaterThanOrEqual(44);
      }
    }
    expect(altos.length).toBeGreaterThan(8);
    const quitar = await page.getByTestId("quitar-A").boundingBox();
    expect(quitar!.width).toBeGreaterThanOrEqual(44);
  });
});

test.describe("6 ambientes", () => {
  test("el riel entra y se navega ambiente por ambiente", async ({ page }) => {
    await listo(page, GRANDE);
    const riel = page.getByTestId("riel-ambientes");
    for (const k of ["cocina", "isla", "bano-principal", "bano-visitas", "lavadero", "quincho", "revisar"]) {
      await expect(riel.getByTestId(`riel-${k}`)).toBeVisible();
    }
    // todo el riel entra en la pantalla (sin recortarse) con una ventana de notebook
    const ultimo = await riel.getByTestId("riel-revisar").boundingBox();
    const ancho = riel.getByTestId("riel-cocina");
    expect((await ancho.boundingBox())!.width).toBeLessThanOrEqual(310);
    expect(ultimo).not.toBeNull();
    await riel.getByTestId("riel-bano-visitas").click();
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "bano-visitas");
    await expect(page.getByTestId("pieza")).toContainText("Falta la medida");
    await riel.getByTestId("riel-quincho").click();
    await expect(page.getByTestId("material-E")).toBeVisible();
    await expect(page.getByTestId("material-F")).toBeVisible();
    await expect(page.getByTestId("resumen-pedido")).toContainText("6 ambientes · 6 presupuestos");
  });

  test("«Usar los de …» agrega los materiales del ambiente anterior", async ({ page }) => {
    await listo(page, GRANDE + "?amb=bano-principal");
    await expect(page.getByTestId("usar-anterior")).toContainText("Usar los de Cocina");
    await page.getByTestId("usar-anterior").click();
    await expect(page.getByTestId("material-C")).toContainText("SILESTONE");
  });

  test("un ambiente que no existe en la URL cae al primero", async ({ page }) => {
    await listo(page, GRANDE + "?amb=nada");
    await expect(page.getByTestId("ambiente-panel")).toHaveAttribute("data-ambiente", "cocina");
  });
});
