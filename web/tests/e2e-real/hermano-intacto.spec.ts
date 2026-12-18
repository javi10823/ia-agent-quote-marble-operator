/**
 * Reconfirmar el pedido NO debe tocar a un presupuesto hermano ya calculado (criterio del plan: «los demás
 * presupuestos quedan intactos»). Compara TODO lo guardado y calculado de B antes y después del recorrido del flujo B.
 *
 * ROJO HOY, a propósito y sin skip/xfail: `POST /pedido/confirmar` vuelve a aplicar el contexto a TODOS los
 * presupuestos no congelados (api/app/modules/agent/router.py, confirmar_pedido → _aplicar_contexto) y reescribe el
 * breakdown de B: `pileta` pasa de «apoyo» (lo que dejó el cálculo) a «De apoyo» (la respuesta del Paso 2),
 * `context_defaults` queda vacío y la etiqueta del chip de piletas del cálculo pasa de «N/A — pileta de apoyo» a «—».
 * Las líneas y los totales de B no cambian (eso lo verifica flujo-b.spec.ts en verde). Ver el reporte del PR.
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
