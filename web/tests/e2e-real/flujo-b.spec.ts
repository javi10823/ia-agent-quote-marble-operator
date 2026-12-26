/**
 * Flujo B · cambiar una respuesta del Paso 2 de un presupuesto ya calculado NO toca a su hermano.
 *
 * Pedido calculado como en el flujo A; después el operador vuelve a la cocina, pone el borde en «No lleva» y
 * reconfirma. A pierde el regrueso (3,69 m² = 1,56 + 2,00 + 0,13 de zócalo) y B queda igual que antes.
 * Valores a mano de las reglas (api/rules/calculation-formulas.md:85-87 y api/tests/golden/test_caso3.py):
 *   la baja del total de A = línea de regrueso + colocación de los 0,13 m² que ya no están.
 *
 * Acá: lo que el operador ve y cobra (líneas, totales, merma, flete, pedido). Lo guardado de B byte a byte vive en
 * hermano-intacto.spec.ts (hoy rojo: ver ahí).
 */
import { expect, test } from "@playwright/test";
import {
  calculoDe, exigirReporteVacio, fotoDe, iniciarServidor, linea, llevarPedidoAlCalculo, pedidoDe, sacarElRegrueso,
} from "./comun";

test.afterEach(async ({ request }, testInfo) => {
  await exigirReporteVacio(request, testInfo);
});

const entero = (t: string) => Number(t.replace("$", "").replace(/\./g, "").split(",")[0]);

test("flujo B: sacar el regrueso en A recalcula A y no cambia lo que se cobra en B", async ({ page, request }) => {
  await iniciarServidor(request, ["e2e_a", "e2e_b"]);
  const { raiz, ids } = await llevarPedidoAlCalculo(page);

  // 1 · foto de B y de A antes del cambio
  const fotoB = await fotoDe(page, ids.B);
  const antesA = await calculoDe(page, ids.A);
  expect(linea(antesA, "regrueso")).toMatchObject({ qty: 2.6, unitPrice: 16710 });
  const pedAntes = await pedidoDe(page, raiz);

  // 2-3 · cambio del borde, despiece de A y recálculo
  await sacarElRegrueso(page, ids.A);
  const verSinRegrueso = async () => {
    const a = await calculoDe(page, ids.A);
    expect(linea(a, "regrueso")).toBeUndefined();
    expect(linea(a, "SILESTONE")?.qty).toBeCloseTo(3.69, 2);
    expect(linea(a, "Colocación")?.qty).toBeCloseTo(3.69, 2);
    const quitado = linea(antesA, "regrueso")!.total + (linea(antesA, "Colocación")!.total - linea(a, "Colocación")!.total);
    expect(entero(antesA.totals.ars.value) - entero(a.totals.ars.value)).toBe(quitado);
    await expect(page.getByTestId("labor-table").getByTestId("labor-row-MO").filter({ hasText: /regrueso/i })).toHaveCount(0);
  };
  await verSinRegrueso();

  // 4 · el hermano cobra lo mismo: líneas, totales, merma; valores a mano; el pedido sigue entero
  const b = await calculoDe(page, ids.B);
  expect(b.lines).toEqual(fotoB.calculo.lines);
  expect(b.totals).toEqual(fotoB.calculo.totals);
  expect(b.merma).toEqual(fotoB.calculo.merma);
  expect(linea(b, "GRANITO")).toMatchObject({ qty: 0.6, unitPrice: 275, total: 165 });
  expect(linea(b, "apoyo")).toMatchObject({ qty: 1, unitPrice: 43097 });
  expect(linea(b, "Colocación")?.qty).toBe(1);
  expect(linea(b, "Flete")).toBeUndefined();
  const ped = await pedidoDe(page, raiz);
  expect(ped.vista).toBe("nueva");
  expect(ped.ambientes).toHaveLength(3);
  expect(ped.ambientes.map((e: any) => e.clave)).toEqual(pedAntes.ambientes.map((e: any) => e.clave));
  await page.goto(`/quotes/${ids.B}/calculo`);
  // el título de la cabecera es el cliente (qheadFallback.getQuoteDisplayName), no el material; la obra sigue guardada
  await expect(page.getByTestId("qhead-title")).toHaveText("Cliente Prueba");
  expect((await fotoDe(page, ids.B)).guardado).toMatchObject({ client_name: "Cliente Prueba", project: "Cliente Prueba - Rosario", localidad: "Rosario" });

  // 5 · recargar el cálculo de A: sigue sin regrueso
  await page.goto(`/quotes/${ids.A}/calculo`);
  await page.reload();
  await expect(page.getByTestId("calc-section-material")).toContainText("3,69");
  await verSinRegrueso();
});
