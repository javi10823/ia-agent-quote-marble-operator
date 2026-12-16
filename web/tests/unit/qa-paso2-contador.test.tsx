import React from "react";
import { describe, expect, it, vi } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { pedidoFromApi } from "@/lib/api/adapters/pedido-from-api";
import { RevisarYGenerar } from "@/components/contexto/ambientes/RevisarYGenerar";
import type { PedidoApi, PedidoApiAmbiente, PedidoApiFaltante } from "@/lib/api/types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
(globalThis as { React?: unknown }).React = React;

function crudo(borde: string | null, piezas: PedidoApiAmbiente["piezas"], faltantes: PedidoApiFaltante[] = []): PedidoApi {
  return {
    vista: "nueva", llave: true, raiz_id: "a", pendientes_total: 0, datos: { pendientes: [] }, sin_ambiente: [],
    ambientes: [{
      clave: "cocina", grupo: "cocina", sub_ambiente: "cocina", etiqueta: "Cocina", orden: 1, grupo_orden: 1,
      comparte_con: null, pendientes: 0, piezas,
      dudas: [{ id: "cocina.borde", sub_ambiente: "cocina", sub_etiqueta: "Cocina", servicio: "borde",
        etiqueta: "Borde", opciones: ["No lleva", "Regrueso"], valor: borde }],
      presupuestos: [{ id: "a", letra: "A", material: "X", material_estado: "ok", opciones_material: [], nota: null,
        estado: "listo", confirmado: false, faltantes }],
    }],
  } as never;
}
const conMedida = [{ descripcion: "Mesada", largo_m: 2, ancho_m: 0.6, falta_medida: false }];

describe("contador del Paso 2 vs lo que bloquea el backend", () => {
  it("borde con efecto y ninguna pieza con medida cuenta como pendiente", () => {
    const vm = pedidoFromApi(crudo("Regrueso", []));
    expect(vm.pendientesTotal).toBe(1);
    expect(vm.ambientes[0].bordeSinMedida).toBe(true);
  });
  it("borde con efecto y una pieza con medida: todo listo", () => {
    expect(pedidoFromApi(crudo("Regrueso", conMedida)).pendientesTotal).toBe(0);
  });
  it("«No lleva» sin medidas no bloquea", () => {
    expect(pedidoFromApi(crudo("No lleva", [])).pendientesTotal).toBe(0);
  });
  it("borde sin contestar sigue contando una sola vez (la duda)", () => {
    expect(pedidoFromApi(crudo(null, [])).pendientesTotal).toBe(1);
  });
  it("un faltante que informa el backend suma, y falta_medida_borde no se cuenta doble", () => {
    const otro: PedidoApiFaltante = { code: "falta_algo_nuevo", campo: "otro", ambiente: "cocina", mensaje: "Falta algo" };
    expect(pedidoFromApi(crudo("No lleva", conMedida, [otro])).pendientesTotal).toBe(1);
    const borde: PedidoApiFaltante = { code: "falta_medida_borde", campo: "borde", ambiente: "cocina", mensaje: "x" };
    expect(pedidoFromApi(crudo("Regrueso", [], [borde, { ...borde }])).pendientesTotal).toBe(1);
    expect(pedidoFromApi(crudo("No lleva", conMedida, [borde])).pendientesTotal).toBe(1);
  });
  it("los faltantes de datos generales (sin ambiente) no se suman al ambiente", () => {
    const dato: PedidoApiFaltante = { code: "falta_client_name", campo: "cliente", mensaje: "Falta el cliente" };
    expect(pedidoFromApi(crudo("No lleva", conMedida, [dato])).ambientes[0].pendientes).toBe(0);
  });
  it("la duda sin contestar y la pieza sin medida del backend no se cuentan doble", () => {
    const f: PedidoApiFaltante[] = [
      { code: "falta_borde", campo: "borde", ambiente: "cocina", mensaje: "a" },
      { code: "falta_medida", campo: "medidas", ambiente: "cocina", mensaje: "b" },
    ];
    const piezas = [{ descripcion: "M", largo_m: null, ancho_m: null, falta_medida: true }];
    expect(pedidoFromApi(crudo(null, piezas, f)).ambientes[0].pendientes).toBe(2);
  });
});

describe("RevisarYGenerar: cada faltante del 422 lleva al ambiente", () => {
  it("clic en un faltante → onIr(clave del ambiente); datos → «revisar»", async () => {
    const onIr = vi.fn();
    const pedido = pedidoFromApi(crudo("No lleva", conMedida));
    const el = document.createElement("div");
    document.body.appendChild(el);
    await act(async () => {
      createRoot(el).render(
        <RevisarYGenerar
          pedido={pedido}
          onIr={onIr}
          onReintentar={() => undefined}
          confirmacion={{
            fase: "error", hechos: 0, total: 0, mensaje: "Faltan datos",
            faltantes: [
              { quote_id: "a", letra: "A", ambiente: "cocina", campo: "borde", code: "falta_medida_borde", mensaje: "Falta la medida" },
              { quote_id: "a", letra: "A", ambiente: "datos", campo: "cliente", code: "falta_client_name", mensaje: "Falta el cliente" },
            ],
          }}
        />,
      );
    });
    await act(async () => {
      el.querySelector<HTMLButtonElement>("[data-testid='faltante-0']")!.click();
    });
    expect(onIr).toHaveBeenLastCalledWith("cocina");
    expect(el.querySelector("[data-testid='faltante-0']")!.textContent).toContain("Cocina");
    await act(async () => {
      el.querySelector<HTMLButtonElement>("[data-testid='faltante-1']")!.click();
    });
    expect(onIr).toHaveBeenLastCalledWith("revisar");
  });
});
