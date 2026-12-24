/**
 * Adaptador del Paso 2 por ambiente: pendientes (dudas + materiales en amarillo + medidas),
 * isla que comparte presupuestos, obra según su origen y la regla de qué vista se muestra.
 */
import { describe, expect, it } from "vitest";
import {
  aplicarPlantillaObra,
  filasRevision,
  obraMostrada,
  pedidoFromApi,
  usaVistaNueva,
} from "@/lib/api/adapters/pedido-from-api";
import type { PedidoApi, PedidoApiAmbiente, PedidoApiPresupuesto } from "@/lib/api/types";

const pres = (id: string, letra: string, estado: PedidoApiPresupuesto["material_estado"] = "ok"): PedidoApiPresupuesto => ({
  id,
  letra,
  material: "SILESTONE BLANCO NORTE",
  material_estado: estado,
  opciones_material: [],
  nota: null,
  estado: "listo",
  confirmado: false,
  faltantes: [],
});

const duda = (servicio: "pileta" | "zocalo", valor: string | null) => ({
  id: `cocina.${servicio}`,
  sub_ambiente: "cocina",
  sub_etiqueta: "Cocina",
  servicio,
  etiqueta: servicio,
  opciones: ["No lleva", "Sí"],
  valor,
});

function amb(over: Partial<PedidoApiAmbiente> = {}): PedidoApiAmbiente {
  return {
    clave: "cocina",
    grupo: "cocina",
    sub_ambiente: "cocina",
    etiqueta: "Cocina",
    orden: 1,
    grupo_orden: 1,
    comparte_con: null,
    pendientes: 0,
    piezas: [{ descripcion: "Mesada", largo_m: 2.6, ancho_m: 0.6, falta_medida: false }],
    dudas: [],
    presupuestos: [pres("a", "A")],
    ...over,
  };
}

function pedido(ambientes: PedidoApiAmbiente[], datos: PedidoApi["datos"] = {}): PedidoApi {
  return { vista: "nueva", llave: true, raiz_id: "a", pendientes_total: 0, datos, ambientes, sin_ambiente: [] };
}

describe("pendientes de un ambiente", () => {
  it("suma dudas sin responder, piezas sin medida y materiales en amarillo", () => {
    const p = pedidoFromApi(
      pedido([
        amb({
          dudas: [duda("pileta", null), duda("zocalo", "Sí")],
          piezas: [{ descripcion: "Vanitory", largo_m: null, ancho_m: null, falta_medida: true }],
          presupuestos: [pres("a", "A"), pres("b", "B", "elegir"), pres("c", "C", "no_en_catalogo")],
        }),
      ]),
    );
    const a = p.ambientes[0];
    expect(a.dudasSinResponder).toBe(1);
    expect(a.piezasSinMedida).toBe(1);
    expect(a.materialesPorResolver).toBe(2);
    expect(a.pendientes).toBe(4);
    expect(p.pendientesTotal).toBe(4);
  });

  it("un material en amarillo cuenta aunque todo lo demás esté respondido", () => {
    const p = pedidoFromApi(pedido([amb({ presupuestos: [pres("a", "A"), pres("b", "B", "elegir")] })]));
    expect(p.pendientesTotal).toBe(1);
  });

  it("todo respondido = 0 pendientes", () => {
    const p = pedidoFromApi(pedido([amb({ dudas: [duda("pileta", "No lleva")] })]));
    expect(p.pendientesTotal).toBe(0);
  });

  it("los datos generales que faltan también frenan", () => {
    const p = pedidoFromApi(pedido([amb()], { pendientes: ["cliente"] }));
    expect(p.pendientesTotal).toBe(1);
  });

  it("la medida se muestra con coma y la que falta no inventa un 0,00", () => {
    const p = pedidoFromApi(
      pedido([
        amb({
          piezas: [
            { descripcion: "Mesada", largo_m: 2.6, ancho_m: 0.6, falta_medida: false },
            { descripcion: "Vanitory", largo_m: null, ancho_m: null, falta_medida: true },
          ],
        }),
      ]),
    );
    expect(p.ambientes[0].piezas[0].medida).toBe("2,60 × 0,60 m");
    expect(p.ambientes[0].piezas[1].medida).toBeNull();
    expect(p.ambientes[0].piezas[1].faltaMedida).toBe(true);
  });
});

describe("isla que comparte presupuestos con la cocina", () => {
  const cocina = amb({ presupuestos: [pres("a", "A"), pres("b", "B", "elegir")] });
  const isla = amb({
    clave: "isla",
    etiqueta: "Isla",
    comparte_con: { clave: "cocina", etiqueta: "Cocina" },
    dudas: [{ ...duda("pileta", null), id: "isla.pileta" }],
    presupuestos: [pres("a", "A"), pres("b", "B", "elegir")],
  });

  it("muestra las mismas letras y guarda con quién comparte", () => {
    const p = pedidoFromApi(pedido([cocina, isla]));
    expect(p.ambientes[1].comparteCon).toEqual({ clave: "cocina", etiqueta: "Cocina" });
    expect(p.ambientes[1].letras).toEqual(["A", "B"]);
  });

  it("el material en amarillo se cuenta una sola vez (en la cocina)", () => {
    const p = pedidoFromApi(pedido([cocina, isla]));
    expect(p.ambientes[0].materialesPorResolver).toBe(1);
    expect(p.ambientes[1].materialesPorResolver).toBe(0);
    expect(p.ambientes[1].pendientes).toBe(1); // su propia duda
    expect(p.nPresupuestos).toBe(2);
  });

  it("«Revisar y generar» lista cada presupuesto una vez y «Completar» va al ambiente con pendientes", () => {
    const filas = filasRevision(pedidoFromApi(pedido([cocina, isla])));
    expect(filas.map((f) => f.letra)).toEqual(["A", "B"]);
    expect(filas.every((f) => f.falta)).toBe(true);
    expect(filas[0].irA).toBe("cocina");
  });
});

describe("un material en dos ambientes", () => {
  it("«Revisar y generar» nombra los dos, suma sus piezas y va al que tiene pendientes", () => {
    const cocina = amb({ presupuestos: [pres("a", "A")] });
    const bano = amb({
      clave: "bano",
      grupo: "bano",
      sub_ambiente: "bano",
      etiqueta: "Baño",
      pendientes: 0,
      dudas: [{ ...duda("pileta", null), id: "bano.pileta" }],
      presupuestos: [pres("a", "A")],
    });
    const filas = filasRevision(pedidoFromApi(pedido([cocina, bano])));
    expect(filas).toHaveLength(1);
    expect(filas[0]).toMatchObject({ ambienteEtiqueta: "Cocina + Baño", piezas: 2, falta: true, irA: "bano" });
  });
});

describe("plano repartido por material (forma real: todos en el mismo grupo)", () => {
  it("cada presupuesto nombra solo sus ambientes y cuenta solo sus piezas", () => {
    const cocina = amb({ presupuestos: [pres("a", "A"), pres("b", "B")] });
    const isla = amb({ clave: "isla", etiqueta: "Isla", presupuestos: [pres("b", "B"), pres("c", "C")] });
    const bano = amb({ clave: "bano", etiqueta: "Baño", presupuestos: [pres("a", "A"), pres("c", "C")] });
    const filas = filasRevision(pedidoFromApi(pedido([cocina, isla, bano])));
    expect(filas.map((f) => [f.letra, f.ambienteEtiqueta, f.piezas])).toEqual([
      ["A", "Cocina + Baño", 2],
      ["B", "Cocina + Isla", 2],
      ["C", "Isla + Baño", 2],
    ]);
  });
});

describe("obra según su origen", () => {
  const plantilla = "{cliente} - {localidad}";

  it("cliente_localidad: se arma en vivo con cliente y localidad", () => {
    const p = pedidoFromApi(
      pedido([amb()], {
        cliente: "Javi test",
        localidad: "Rosario",
        obra: { valor: "viejo", origen: "cliente_localidad" },
        obra_plantilla: plantilla,
      }),
    );
    expect(p.datos.obra).toBe("Javi test - Rosario");
    expect(p.datos.obraOrigen).toBe("cliente_localidad");
  });

  it("cliente_localidad sin localidad: queda lo que mandó el backend", () => {
    expect(
      obraMostrada({ obra: "Javi test", obraOrigen: "cliente_localidad", obraPlantilla: plantilla, cliente: "Javi test", localidad: null }),
    ).toBe("Javi test");
  });

  it("brief y editado: se respeta el valor, aunque cambie el cliente", () => {
    for (const origen of ["brief", "editado"] as const) {
      const p = pedidoFromApi(
        pedido([amb()], {
          cliente: "Otro",
          localidad: "Funes",
          obra: { valor: "Casa Funes", origen },
          obra_plantilla: plantilla,
        }),
      );
      expect(p.datos.obra).toBe("Casa Funes");
    }
  });

  it("la plantilla devuelve null si falta cliente o localidad", () => {
    expect(aplicarPlantillaObra(plantilla, "Javi", "")).toBeNull();
    expect(aplicarPlantillaObra(plantilla, "Javi", "Rosario")).toBe("Javi - Rosario");
  });
});

describe("qué vista se muestra", () => {
  it("nueva solo con vista:nueva Y llave:true", () => {
    expect(usaVistaNueva(pedido([amb()]))).toBe(true);
  });
  it("llave apagada → la vieja", () => {
    expect(usaVistaNueva({ ...pedido([amb()]), llave: false })).toBe(false);
  });
  it("vista:vieja, nada o error → la vieja", () => {
    expect(usaVistaNueva({ vista: "vieja" })).toBe(false);
    expect(usaVistaNueva(null)).toBe(false);
    expect(usaVistaNueva(undefined)).toBe(false);
  });
});
