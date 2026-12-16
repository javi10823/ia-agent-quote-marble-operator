/**
 * Mocks del Paso 2 por ambiente (modo sin backend). Dos pedidos de prueba:
 *   PEDIDO-JAVI-TEST  → el caso real «Javi test» (cocina + isla propia + baño vanitory)
 *   PEDIDO-6-AMB      → obra grande de 6 ambientes
 * Cualquier otro id contesta `vista:"vieja"` (la pantalla de siempre).
 * El mock se comporta como el backend: cada escritura recalcula pendientes y devuelve el pedido entero.
 */
import {
  PedidoApiError,
  PedidoIncompletoError,
  type PedidoApi,
  type PedidoApiAmbiente,
  type PedidoApiDuda,
  type PedidoApiPieza,
  type PedidoApiPresupuesto,
  type PedidoApiRespuesta,
  type PedidoConfirmarRespuesta,
  type PedidoMedidaInput,
  type PedidoPatchInput,
  type PedidoServicio,
} from "./types";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

const CATALOGO = [
  "SILESTONE BLANCO NORTE",
  "GRANITO BLANCO CEARÁ",
  "GRANITO GRIS MARA",
  "GRANITO NEGRO BRASIL",
  "MÁRMOL CARRARA",
  "MÁRMOL TRAVERTINO",
  "MÁRMOL BOTTICINO",
  "DEKTON KELYA",
];
const MAX_MATERIALES = 4;

const OPC: Record<PedidoServicio, string[]> = {
  pileta: ["No lleva", "De apoyo", "Empotrada", "Johnson"],
  zocalo: ["No lleva", "Sí, 5 cm", "Sí, 7 cm"],
  anafe: ["No", "Sí"],
  borde: ["No lleva", "Frentín", "Regrueso", "Faldón"],
};
const ETIQ: Record<PedidoServicio, string> = {
  pileta: "Pileta",
  zocalo: "Zócalo",
  anafe: "Anafe",
  borde: "Frentín, regrueso o faldón",
};

interface Grupo {
  clave: string;
  presupuestos: Array<Omit<PedidoApiPresupuesto, "letra" | "estado" | "faltantes" | "confirmado">>;
}
interface Entrada {
  clave: string;
  grupo: string;
  sub: string;
  etiqueta: string;
  comparteCon: { clave: string; etiqueta: string } | null;
  piezas: PedidoApiPieza[];
  dudas: PedidoApiDuda[];
}
interface Store {
  quoteId: string;
  datos: NonNullable<PedidoApi["datos"]>;
  grupos: Grupo[];
  entradas: Entrada[];
  seq: number;
}

const pieza = (descripcion: string, largo_m: number | null, ancho_m: number | null): PedidoApiPieza => ({
  descripcion,
  largo_m,
  ancho_m,
  falta_medida: largo_m == null || ancho_m == null,
});

function duda(
  clave: string,
  sub: string,
  subEtiqueta: string,
  servicio: PedidoServicio,
  valor: string | null = null,
  opciones = OPC[servicio],
): PedidoApiDuda {
  return {
    id: `${clave}.${servicio}`,
    sub_ambiente: sub,
    sub_etiqueta: subEtiqueta,
    servicio,
    etiqueta: ETIQ[servicio],
    opciones,
    valor,
  };
}

function mat(
  store: { seq: number },
  material: string,
  estado: PedidoApiPresupuesto["material_estado"] = "ok",
  nota: string | null = "del brief",
  opciones: string[] = [],
): Grupo["presupuestos"][number] {
  return {
    id: `mk-${++store.seq}`,
    material,
    material_estado: estado,
    opciones_material: opciones,
    nota,
  };
}

function ambiente(
  clave: string,
  etiqueta: string,
  piezas: PedidoApiPieza[],
  dudas: Array<[PedidoServicio] | [PedidoServicio, string | null]>,
  opts: { grupo?: string; comparteCon?: Entrada["comparteCon"]; sinOpciones?: Partial<Record<PedidoServicio, string[]>> } = {},
): Entrada {
  return {
    clave,
    grupo: opts.grupo ?? clave,
    sub: clave,
    etiqueta,
    comparteCon: opts.comparteCon ?? null,
    piezas,
    dudas: dudas.map(([s, v]) => duda(clave, clave, etiqueta, s, v ?? null, opts.sinOpciones?.[s])),
  };
}

function construir(quoteId: string): Store | null {
  const st = { seq: 0 } as Store;
  if (quoteId === "PEDIDO-JAVI-TEST") {
    st.quoteId = quoteId;
    st.datos = {
      cliente: "Javi test",
      contacto: null,
      localidad: "Rosario",
      plazo: "30 días",
      obra: { valor: "Javi test - Rosario", origen: "cliente_localidad" },
      obra_plantilla: "{cliente} - {localidad}",
      pendientes: [],
    };
    st.grupos = [
      {
        clave: "cocina",
        presupuestos: [
          mat(st, "SILESTONE BLANCO NORTE", "ok", "del brief · en catálogo"),
          mat(st, "Granito Blanco", "elegir", "«algún granito blanco»: confirmá cuál", [
            "GRANITO BLANCO CEARÁ",
            "GRANITO BLANCO DALLAS",
          ]),
        ],
      },
      {
        clave: "bano",
        presupuestos: [
          mat(st, "Mármol barato · opción 1", "no_en_catalogo", "no está en el catálogo: elegí cuál", [
            "MÁRMOL CARRARA",
            "MÁRMOL TRAVERTINO",
          ]),
          mat(st, "Mármol barato · opción 2", "no_en_catalogo", "no está en el catálogo: elegí cuál", [
            "MÁRMOL CARRARA",
            "MÁRMOL BOTTICINO",
          ]),
        ],
      },
    ];
    st.entradas = [
      ambiente("cocina", "Cocina", [pieza("Mesada", 2.6, 0.6)], [["pileta"], ["zocalo", "Sí, 5 cm"], ["anafe"], ["borde"]]),
      ambiente("isla", "Isla", [pieza("Isla", 2, 1)], [["pileta"], ["anafe"], ["borde"]], {
        grupo: "cocina",
        comparteCon: { clave: "cocina", etiqueta: "Cocina" },
      }),
      ambiente("bano", "Baño · vanitory", [pieza("Vanitory", null, null)], [["pileta"], ["zocalo"], ["borde"]], {
        sinOpciones: { pileta: OPC.pileta.slice(0, 3) },
      }),
    ];
    return st;
  }
  if (quoteId === "PEDIDO-6-AMB") {
    st.quoteId = quoteId;
    st.datos = {
      cliente: "Estudio Ferrari",
      contacto: "341 555 0101",
      localidad: "Funes",
      plazo: "45 días",
      obra: { valor: "Casa Funes", origen: "brief" },
      obra_plantilla: "{cliente} - {localidad}",
      pendientes: [],
    };
    st.grupos = [
      { clave: "cocina", presupuestos: [mat(st, "SILESTONE BLANCO NORTE")] },
      { clave: "bano-principal", presupuestos: [mat(st, "MÁRMOL CARRARA")] },
      { clave: "bano-visitas", presupuestos: [mat(st, "MÁRMOL CARRARA")] },
      { clave: "lavadero", presupuestos: [mat(st, "GRANITO GRIS MARA")] },
      {
        clave: "quincho",
        presupuestos: [mat(st, "GRANITO NEGRO BRASIL"), mat(st, "GRANITO GRIS MARA", "ok", "opción 2")],
      },
    ];
    st.entradas = [
      ambiente("cocina", "Cocina", [pieza("Mesada en L", 3.2, 0.62)], [["pileta"], ["zocalo"], ["anafe"], ["borde"]]),
      ambiente("isla", "Isla", [pieza("Tapa", 2.4, 1)], [["borde"]], {
        grupo: "cocina",
        comparteCon: { clave: "cocina", etiqueta: "Cocina" },
      }),
      ambiente("bano-principal", "Baño principal", [pieza("Vanitory", 1.4, 0.5)], [["pileta"], ["zocalo"], ["borde"]], {
        sinOpciones: { pileta: OPC.pileta.slice(0, 3) },
      }),
      ambiente("bano-visitas", "Baño de visitas", [pieza("Vanitory", null, null)], [["pileta"], ["borde"]], {
        sinOpciones: { pileta: OPC.pileta.slice(0, 3) },
      }),
      ambiente("lavadero", "Lavadero", [pieza("Mesada", 1.2, 0.6)], [["pileta"], ["zocalo"], ["borde"]]),
      ambiente("quincho", "Quincho", [pieza("Mesada", 2.8, 0.6), pieza("Barra", 2, 0.4)], [["pileta"], ["zocalo"], ["borde"]]),
    ];
    return st;
  }
  return null;
}

const stores = new Map<string, Store>();

export function _resetPedidoStore(): void {
  stores.clear();
}

function store(quoteId: string): Store | null {
  if (!stores.has(quoteId)) {
    const s = construir(quoteId);
    if (!s) return null;
    stores.set(quoteId, s);
  }
  return stores.get(quoteId) ?? null;
}

const LETRAS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";

/** Arma el pedido como lo devuelve el backend: letras en orden, pendientes y estados recalculados. */
function vista(s: Store): PedidoApi {
  const letras = new Map<string, string>();
  let n = 0;
  for (const g of s.grupos) for (const p of g.presupuestos) letras.set(p.id, LETRAS[n++] ?? String(n));
  const ambientes: PedidoApiAmbiente[] = s.entradas.map((e, i) => {
    const g = s.grupos.find((x) => x.clave === e.grupo)!;
    const pres: PedidoApiPresupuesto[] = g.presupuestos.map((p) => {
      const falt = [
        ...e.piezas.filter((x) => x.falta_medida).map((x) => ({
          code: "falta_medida",
          campo: "medidas",
          ambiente: e.clave,
          mensaje: `Falta la medida de ${x.descripcion}`,
        })),
        ...(p.material_estado !== "ok"
          ? [{ code: "material_sin_elegir", campo: "material", ambiente: e.clave, mensaje: "Falta elegir el material" }]
          : []),
      ];
      return { ...p, letra: letras.get(p.id)!, estado: falt.length ? "faltan_datos" : "listo", confirmado: false, faltantes: falt };
    });
    const pend =
      e.dudas.filter((d) => d.valor == null).length +
      e.piezas.filter((x) => x.falta_medida).length +
      (e.comparteCon ? 0 : g.presupuestos.filter((p) => p.material_estado !== "ok").length);
    return {
      clave: e.clave,
      grupo: e.grupo,
      sub_ambiente: e.sub,
      etiqueta: e.etiqueta,
      orden: i + 1,
      grupo_orden: s.grupos.findIndex((x) => x.clave === e.grupo) + 1,
      comparte_con: e.comparteCon,
      pendientes: pend,
      piezas: e.piezas,
      dudas: e.dudas,
      presupuestos: pres,
    };
  });
  const datos = { ...s.datos, pendientes: datosPendientes(s) };
  return {
    vista: "nueva",
    llave: true,
    raiz_id: s.grupos[0].presupuestos[0].id,
    pendientes_total: ambientes.reduce((t, a) => t + a.pendientes, 0) + datos.pendientes.length,
    datos,
    ambientes,
    sin_ambiente: [],
  };
}

function datosPendientes(s: Store): string[] {
  const out: string[] = [];
  if (!s.datos.cliente) out.push("cliente");
  if (!s.datos.obra?.valor) out.push("obra");
  if (!s.datos.localidad) out.push("localidad");
  return out;
}

const copia = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
function req(quoteId: string): Store {
  const s = store(quoteId);
  if (!s) throw new PedidoApiError("no_es_pedido", "Este presupuesto no usa la vista por ambiente.", 404);
  return s;
}
function entrada(s: Store, clave: string): Entrada {
  const e = s.entradas.find((x) => x.clave === clave);
  if (!e) throw new PedidoApiError("ambiente_inexistente", "No existe ese ambiente.", 404);
  return e;
}

let fallasGet = 0;
export async function getPedido(quoteId: string, options?: { signal?: AbortSignal }): Promise<PedidoApiRespuesta> {
  await wait(60);
  if (options?.signal?.aborted) throw new DOMException("Aborted", "AbortError");
  // Mock de «falló la carga»: la primera vez 502, la segunda (Reintentar) anda.
  if (quoteId === "PEDIDO-GET-FALLA" && fallasGet++ === 0) throw new PedidoApiError("error", "HTTP 502", 502);
  if (quoteId === "PEDIDO-GET-FALLA") return copia(vista(construir("PEDIDO-JAVI-TEST")!));
  // Mock de «llave apagada»: el backend ofrece la vista nueva pero la llave está en false.
  if (quoteId === "PEDIDO-LLAVE-OFF") return { ...copia(vista(construir("PEDIDO-JAVI-TEST")!)), llave: false };
  const s = store(quoteId);
  return s ? copia(vista(s)) : { vista: "vieja" };
}

export async function patchPedido(quoteId: string, input: PedidoPatchInput): Promise<PedidoApi> {
  await wait(40);
  const s = req(quoteId);
  const d = input.datos;
  if (d) {
    if (d.cliente !== undefined) s.datos.cliente = d.cliente || null;
    if (d.localidad !== undefined) s.datos.localidad = d.localidad || null;
    if (d.plazo !== undefined) s.datos.plazo = d.plazo || null;
    if (d.telefono !== undefined || d.email !== undefined)
      s.datos.contacto = [d.telefono, d.email].filter(Boolean).join(" · ") || null;
    if (d.obra !== undefined) s.datos.obra = { valor: d.obra, origen: "editado" };
  }
  for (const a of input.ambientes ?? []) {
    const e = entrada(s, a.clave);
    for (const [srv, valor] of Object.entries(a.respuestas)) {
      const du = e.dudas.find((x) => x.servicio === srv);
      if (du) du.valor = valor ?? null;
    }
  }
  // La obra por defecto se rearma sola mientras sale de cliente + localidad.
  if (s.datos.obra?.origen === "cliente_localidad" && s.datos.cliente && s.datos.localidad)
    s.datos.obra = { valor: `${s.datos.cliente} - ${s.datos.localidad}`, origen: "cliente_localidad" };
  return copia(vista(s));
}

export async function addPedidoMaterial(
  quoteId: string,
  clave: string,
  input: { material: string } | { copiar_de: string },
): Promise<PedidoApi> {
  await wait(40);
  const s = req(quoteId);
  const g = s.grupos.find((x) => x.clave === entrada(s, clave).grupo)!;
  if ("copiar_de" in input) {
    const origen = s.grupos.find((x) => x.clave === entrada(s, input.copiar_de).grupo)!;
    for (const p of origen.presupuestos) {
      if (g.presupuestos.some((x) => x.material?.toLowerCase() === p.material?.toLowerCase())) continue;
      if (g.presupuestos.length >= MAX_MATERIALES)
        throw new PedidoApiError("demasiados_materiales", "Son demasiados materiales.", 422, { maximo: MAX_MATERIALES });
      g.presupuestos.push({ ...copia(p), id: `mk-${++s.seq}` });
    }
    return copia(vista(s));
  }
  const material = input.material.trim();
  const hit = CATALOGO.find((m) => m.toLowerCase() === material.toLowerCase());
  if (!hit)
    throw new PedidoApiError("material_no_en_catalogo", "Ese material no está en el catálogo.", 422, {
      opciones: CATALOGO.filter((m) => m.toLowerCase().includes(material.toLowerCase().slice(0, 4))).slice(0, 4),
    });
  if (g.presupuestos.length >= MAX_MATERIALES)
    throw new PedidoApiError("demasiados_materiales", "Son demasiados materiales.", 422, { maximo: MAX_MATERIALES });
  g.presupuestos.push(mat(s, hit, "ok", "agregado a mano"));
  return copia(vista(s));
}

export async function setPedidoMaterial(quoteId: string, presupuestoId: string, material: string): Promise<PedidoApi> {
  await wait(40);
  const s = req(quoteId);
  const p = s.grupos.flatMap((g) => g.presupuestos).find((x) => x.id === presupuestoId);
  if (!p) throw new PedidoApiError("presupuesto_inexistente", "No existe ese presupuesto.", 404);
  const hit = CATALOGO.find((m) => m.toLowerCase() === material.toLowerCase());
  if (!hit)
    throw new PedidoApiError("material_no_en_catalogo", "Ese material no está en el catálogo.", 422, { opciones: [] });
  p.material = hit;
  p.material_estado = "ok";
  p.nota = "elegido a mano";
  p.opciones_material = [];
  return copia(vista(s));
}

export async function deletePedidoPresupuesto(
  quoteId: string,
  presupuestoId: string,
): Promise<PedidoApi & { eliminado?: string; quote_id_actual?: string }> {
  await wait(40);
  const s = req(quoteId);
  const g = s.grupos.find((x) => x.presupuestos.some((p) => p.id === presupuestoId));
  if (!g) throw new PedidoApiError("presupuesto_inexistente", "No existe ese presupuesto.", 404);
  if (g.presupuestos.length <= 1)
    throw new PedidoApiError("ultimo_del_ambiente", "Es el único material del ambiente.", 409);
  g.presupuestos = g.presupuestos.filter((p) => p.id !== presupuestoId);
  const v = vista(s);
  return { ...copia(v), eliminado: presupuestoId, quote_id_actual: v.raiz_id };
}

export async function addPedidoMedida(quoteId: string, clave: string, input: PedidoMedidaInput): Promise<PedidoApi> {
  await wait(40);
  const s = req(quoteId);
  const e = entrada(s, clave);
  const p = e.piezas.find((x) => x.falta_medida && x.descripcion.toLowerCase() === input.descripcion.trim().toLowerCase());
  if (p) {
    p.largo_m = input.largo_mm / 1000;
    p.ancho_m = input.ancho_mm / 1000;
    p.falta_medida = false;
  } else {
    e.piezas.push(pieza(input.descripcion.trim(), input.largo_mm / 1000, input.ancho_mm / 1000));
  }
  return copia(vista(s));
}

export async function confirmarPedido(quoteId: string, input: PedidoPatchInput = {}): Promise<PedidoConfirmarRespuesta> {
  await wait(60);
  const s = req(quoteId);
  if (input.datos || input.ambientes) await patchPedido(quoteId, input);
  const v = vista(s);
  const faltantes = v.ambientes
    .filter((a) => !a.comparte_con)
    .flatMap((a) =>
      a.presupuestos.flatMap((p) =>
        p.faltantes.map((f) => ({
          quote_id: p.id,
          letra: p.letra,
          ambiente: a.etiqueta,
          campo: f.campo,
          code: f.code,
          mensaje: f.mensaje,
        })),
      ),
    );
  const dudas = v.ambientes.flatMap((a) =>
    a.dudas
      .filter((d) => d.valor == null)
      .map((d) => ({
        quote_id: a.presupuestos[0].id,
        letra: a.presupuestos[0].letra,
        ambiente: a.etiqueta,
        campo: d.servicio,
        code: `falta_${d.servicio}`,
        mensaje: `${a.etiqueta}: falta ${d.etiqueta.toLowerCase()}`,
      })),
  );
  const todos = [...faltantes, ...dudas];
  if (todos.length) throw new PedidoIncompletoError(todos);
  const presupuestos = Array.from(new Map(v.ambientes.flatMap((a) => a.presupuestos).map((p) => [p.id, p] as const)).values()).map(
    (p) => ({ id: p.id, letra: p.letra }),
  );
  return { ok: true, presupuestos, primero: presupuestos[0].id };
}

/** Mock del aviso `[CONTEXT_CONFIRMED]` a Valentina: una demora corta y listo (nunca rechaza). */
export async function enviarContextoConfirmado(_quoteId: string): Promise<string | null> {
  await wait(350);
  return null;
}
