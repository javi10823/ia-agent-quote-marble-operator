/**
 * Flujo A · del brief al cálculo con el backend REAL (cassettes del modelo escritos a mano).
 *
 * Brief de UNA línea + chips (cliente y plazo) como en la interfaz; cocina + isla en Silestone y baño en Negro Brasil.
 * Los números esperados están derivados A MANO de las reglas (CLAUDE.md, api/rules/calculation-formulas.md), igual
 * que api/tests/golden/esperados/caso1.py; no salen de la salida del sistema.
 *   m² de A = 1,56 (mesada 2,60×0,60) + 2,00 (isla 2×1) + 0,13 (zócalo 2,60×0,05) + 0,13 (regrueso 2,60×0,05) = 3,82
 *   precios unitarios con IVA: Silestone floor(429×1,21)=519 · colocación round(49698,65×1,21)=60135
 *   regrueso round(13810,06×1,21)=16710 · flete Rosario round(42975,21×1,21)=52000
 *   B = vanitory 1,20×0,50 = 0,60 m² × floor(228×1,21)=275 → 165; sin merma (Negro Brasil); colocación mínima 1.
 */
import { expect, test } from "@playwright/test";
import {
  calculoDe, crearPedidoDesdeBrief, exigirReporteVacio, iniciarServidor, letras, linea, login, pedidoDe, reUrl, responderPaso2,
} from "./comun";

test.afterEach(async ({ request }, testInfo) => {
  await exigirReporteVacio(request, testInfo);
});

test("flujo A: brief con chips → contexto → Paso 2 → despiece → cálculo de A y de B, y todo sobrevive a la recarga", async ({ page, request }) => {
  await login(page);
  await iniciarServidor(request, ["e2e_a"]);

  // 2-3 · el brief llega a la pantalla nueva con 3 ambientes y 2 presupuestos
  const raiz = await crearPedidoDesdeBrief(page);
  await expect(page.getByTestId("context-view")).toHaveAttribute("data-vista", "ambientes");
  await expect(page.getByTestId("resumen-pedido")).toContainText("3 ambientes · 2 presupuestos");
  for (const clave of ["cocina", "isla", "bano"]) await expect(page.getByTestId(`riel-${clave}`)).toBeVisible();
  await expect(page.getByTestId("dato-localidad-valor")).toHaveText("Rosario");
  await expect(page.getByTestId("dato-plazo-valor")).toHaveText("30 días");
  await expect(page.getByTestId("dato-obra-valor")).toHaveText("Cliente Prueba - Rosario");
  const ped0 = await pedidoDe(page, raiz);
  expect(ped0.vista).toBe("nueva");
  const ids = letras(ped0);
  expect(Object.keys(ids).sort()).toEqual(["A", "B"]);
  const materiales = Object.fromEntries(ped0.ambientes.flatMap((e: any) => e.presupuestos.map((p: any) => [p.letra, p.material])));
  expect(materiales).toEqual({ A: "Silestone Blanco Norte", B: "Granito Negro Brasil" });

  // 4 · Paso 2 por la pantalla y confirmar el pedido
  await responderPaso2(page);
  await page.getByTestId("riel-revisar").click();
  const confirmar = page.getByTestId("confirmar-pedido");
  await expect(confirmar).toBeEnabled();
  await confirmar.click();
  await page.waitForURL(reUrl("despiece", ids.A), { timeout: 60_000 });

  // 5 · despiece de A: 1,56 + 2,00 + 0,13 + 0,13 = 3,82 m² en 4 piezas
  await expect(page.getByTestId("despiece-summary")).toContainText("4 piezas · 3.82 m²");
  await page.getByTestId("confirm-despiece").click();
  await page.waitForURL(reUrl("calculo", ids.A), { timeout: 60_000 });

  // 6 · cálculo de A
  const verCalculoA = async () => {
    await expect(page.getByTestId("calc-section-material")).toContainText("3,82");
    await expect(page.getByTestId("calc-section-material")).toContainText("519");
    // la fila de regrueso muestra cantidad, base sin IVA y total con IVA: 2,60 ml × 16.710 = 43.446
    const regrueso = page.getByTestId("labor-table").getByTestId("labor-row-MO").filter({ hasText: /regrueso/i });
    await expect(regrueso).toHaveCount(1);
    await expect(regrueso).toContainText("2,60");
    await expect(regrueso).toContainText("13.810,06");
    await expect(regrueso).toContainText("43.446");
    await expect(page.getByTestId("calc-section-flete")).toContainText("52.000");
  };
  await verCalculoA();
  const valoresA = async () => {
    const a = await calculoDe(page, ids.A);
    expect(linea(a, "SILESTONE")).toMatchObject({ qty: 3.82, unitPrice: 519 });
    expect(linea(a, "Colocación")).toMatchObject({ qty: 3.82, unitPrice: 60135 });
    expect(linea(a, "pegado pileta")).toMatchObject({ qty: 1, unitPrice: 65147 });
    expect(linea(a, "anafe")).toMatchObject({ qty: 1, unitPrice: 43097 });
    expect(linea(a, "regrueso")).toMatchObject({ qty: 2.6, unitPrice: 16710 });
    expect(linea(a, "Flete")?.total).toBe(52000);
  };
  await valoresA();
  // observación (no bloquea): la cabecera con otro m² que el despiece, ver el reporte
  test.info().annotations.push({ type: "qhead-sub", description: (await page.getByTestId("qhead-sub").innerText()).replace(/\s+/g, " ") });

  // 7 · B: despiece 0,60 m², confirmar y cálculo
  await page.goto(`/quotes/${ids.B}/despiece`);
  await expect(page.getByTestId("despiece-summary")).toContainText("1 piezas · 0.60 m²");
  await page.getByTestId("confirm-despiece").click();
  await page.waitForURL(reUrl("calculo", ids.B), { timeout: 60_000 });
  const valoresB = async () => {
    const b = await calculoDe(page, ids.B);
    expect(linea(b, "GRANITO")).toMatchObject({ qty: 0.6, unitPrice: 275, total: 165 });
    expect(linea(b, "apoyo")).toMatchObject({ qty: 1, unitPrice: 43097 });
    expect(linea(b, "Colocación")?.qty).toBe(1);
    expect(b.merma.status).toBe("na");
    expect(linea(b, "Flete")).toBeUndefined();
    expect(b.lines.some((l) => l.section === "flete")).toBe(false);
  };
  await valoresB();

  // 8 · recarga: los mismos números en pantalla y en la API, y el pedido sigue siendo de 3 ambientes
  await page.reload();
  await expect(page.getByTestId("calc-section-material")).toContainText("0,60");
  await valoresB();
  await page.goto(`/quotes/${ids.A}/calculo`);
  await verCalculoA();
  await valoresA();
  await page.goto(`/quotes/${ids.A}/contexto`);
  await expect(page.getByTestId("context-view")).toHaveAttribute("data-vista", "ambientes");
  await page.getByTestId("riel-cocina").click();
  await expect(page.getByTestId("opcion-cocina.borde-Regrueso")).toHaveAttribute("aria-pressed", "true");
  const ped1 = await pedidoDe(page, ids.A);
  expect(ped1.vista).toBe("nueva");
  expect(ped1.ambientes.map((e: any) => e.clave)).toEqual(["cocina", "isla", "bano"]);
});
