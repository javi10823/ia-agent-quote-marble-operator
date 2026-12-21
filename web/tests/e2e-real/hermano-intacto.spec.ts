/**
 * Reconfirmar el pedido NO debe tocar a un presupuesto hermano ya calculado (criterio del plan: «los demás
 * presupuestos quedan intactos»). Compara TODO lo guardado y calculado de B antes y después del recorrido del flujo B.
 *
 * Antes `POST /pedido/confirmar` volvía a aplicar el contexto a TODOS los presupuestos no congelados
 * (api/app/modules/agent/router.py, confirmar_pedido → _aplicar_contexto) y reescribía el breakdown de B (`pileta` de
 * «apoyo» a «De apoyo», `context_defaults` vacío, etiqueta del chip de piletas de «N/A — pileta de apoyo» a «—»).
 * Ahora un hermano ya calculado no se reescribe, y este test lo vigila: tiene que estar en verde.
 */
import { expect, test } from "@playwright/test";
import { exigirReporteVacio, fotoDe, iniciarServidor, llevarPedidoAlCalculo, sacarElRegrueso } from "./comun";

test.afterEach(async ({ request }, testInfo) => {
  await exigirReporteVacio(request, testInfo);
});

test("hermano ya calculado: lo guardado y calculado de B no cambia al reconfirmar el pedido", async ({ page, request }) => {
  await iniciarServidor(request, ["e2e_a", "e2e_b"]);
  const { ids } = await llevarPedidoAlCalculo(page);
  const fotoB = await fotoDe(page, ids.B);
  await sacarElRegrueso(page, ids.A);
  expect(await fotoDe(page, ids.B)).toEqual(fotoB);
});
