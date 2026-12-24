/**
 * Adaptador del Paso 2 por ambiente: GET /api/quotes/{id}/pedido → modelo de la pantalla.
 *
 * Lo que cuenta como «pendiente» de un ambiente (lo que frena el confirmar):
 *   - cada duda sin respuesta,
 *   - cada pieza a la que le falta la medida,
 *   - cada material «por elegir» o «no está en el catálogo» (los amarillos).
 *   - el borde contestado con efecto cuando ninguna pieza tiene medida (no hay de dónde sacar los metros),
 *   - cualquier otro faltante que el backend informe para ese ambiente (`presupuestos[].faltantes`).
 * Los contadores del backend (`pendientes`, `pendientes_total`) no se usan: se quedan viejos mientras
 * se ve al instante lo que se contesta; lo que sí se usa son sus faltantes por presupuesto.
 * Si el ambiente comparte presupuestos con otro (la isla con la cocina) los materiales
 * los cuenta el ambiente dueño, así no se cuentan dos veces.
 */
import type {
  PedidoApi,
  PedidoApiAmbiente,
  PedidoApiDuda,
  PedidoApiFaltante,
  PedidoApiPieza,
  PedidoApiPresupuesto,
  PedidoApiRespuesta,
  PedidoObraOrigen,
} from "../types";

export interface PiezaVM {
  descripcion: string;
  medida: string | null;
  faltaMedida: boolean;
}

export interface AmbienteVM {
  clave: string;
  grupo: string;
  etiqueta: string;
  /** Posición en el riel (1, 2, 3…). */
  num: number;
  comparteCon: { clave: string; etiqueta: string } | null;
  sinAgregarMaterial?: boolean;
  piezas: PiezaVM[];
  dudas: PedidoApiDuda[];
  presupuestos: PedidoApiPresupuesto[];
  letras: string[];
  dudasSinResponder: number;
  materialesPorResolver: number;
  piezasSinMedida: number;
  /** Borde con efecto contestado y ninguna pieza con medida: no se pueden calcular los metros. */
  bordeSinMedida: boolean;
  /** Otros faltantes que informa el backend para este ambiente (sin repetir los de arriba). */
  otrosFaltantes: PedidoApiFaltante[];
  pendientes: number;
}

export interface DatosVM {
  cliente: string | null;
  contacto: string | null;
  localidad: string | null;
  localidadPorDefecto: boolean;
  clienteDelPlano: boolean;
  plazo: string | null;
  obra: string;
  obraOrigen: PedidoObraOrigen;
  obraPlantilla: string;
  /** Datos obligatorios que faltan: cliente, obra, localidad. */
  pendientes: string[];
}

export interface PedidoVM {
  raizId: string;
  ambientes: AmbienteVM[];
  datos: DatosVM;
  pendientesTotal: number;
  nPresupuestos: number;
}

/** La vista nueva se muestra SOLO si el backend la ofrece Y la llave está prendida. */
export function usaVistaNueva(raw: PedidoApiRespuesta | null | undefined): raw is PedidoApi {
  return !!raw && raw.vista === "nueva" && raw.llave === true;
}

const fmt = (n: number) => n.toLocaleString("es-AR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function piezaVM(p: PedidoApiPieza): PiezaVM {
  const tiene = !p.falta_medida && p.largo_m != null && p.ancho_m != null;
  return {
    descripcion: p.descripcion,
    medida: tiene ? `${fmt(p.largo_m as number)} × ${fmt(p.ancho_m as number)} m` : null,
    faltaMedida: p.falta_medida,
  };
}

/** «{cliente} - {localidad}» con la plantilla de la config; null si falta alguno de los dos. */
export function aplicarPlantillaObra(
  plantilla: string,
  cliente: string | null | undefined,
  localidad: string | null | undefined,
): string | null {
  const c = (cliente ?? "").trim();
  const l = (localidad ?? "").trim();
  if (!plantilla || !c || !l) return null;
  return plantilla.replace("{cliente}", c).replace("{localidad}", l);
}

/** La obra que se muestra: mientras salga de cliente + localidad, se rearma en vivo con la plantilla. */
export function obraMostrada(d: {
  obra: string;
  obraOrigen: PedidoObraOrigen;
  obraPlantilla: string;
  cliente: string | null;
  localidad: string | null;
}): string {
  if (d.obraOrigen === "cliente_localidad")
    return aplicarPlantillaObra(d.obraPlantilla, d.cliente, d.localidad) ?? d.obra;
  return d.obra;
}

const CODIGO_BORDE_SIN_MEDIDA = "falta_medida_borde";

/** «No lleva» / «No» = el borde no suma metros. Cualquier otra opción contestada sí. */
const sinEfecto = (valor: string) => /^no(\s|$)/i.test(valor.trim());

export function ambienteVM(a: PedidoApiAmbiente, num: number): AmbienteVM {
  const piezas = a.piezas.map(piezaVM);
  const dudasSinResponder = a.dudas.filter((d) => d.valor == null || d.valor === "").length;
  const piezasSinMedida = piezas.filter((p) => p.faltaMedida).length;
  const materialesPorResolver = a.comparte_con
    ? 0
    : a.presupuestos.filter((p) => p.material_estado !== "ok").length;
  const servicios = new Set(a.dudas.map((d) => d.servicio as string));
  const delBackend = a.presupuestos
    .flatMap((p) => p.faltantes ?? [])
    .filter((f) => f.ambiente === a.sub_ambiente); // sin ambiente = datos generales (los cuenta `datos.pendientes`)
  const bordeConEfecto = a.dudas.some((d) => d.servicio === "borde" && !!d.valor && !sinEfecto(d.valor));
  const algunaMedida = a.piezas.some((p) => !p.falta_medida && p.largo_m != null && p.largo_m > 0);
  const bordeSinMedida =
    (bordeConEfecto && !algunaMedida) || delBackend.some((f) => f.code === CODIGO_BORDE_SIN_MEDIDA);
  // Lo que ya cuenta la pantalla (piezas, material, dudas sin contestar) no se suma dos veces.
  const vistos = new Set<string>();
  const otrosFaltantes = delBackend.filter((f) => {
    if (f.code === CODIGO_BORDE_SIN_MEDIDA || f.campo === "medidas" || f.campo === "material") return false;
    if (f.code.startsWith("material_") || f.code === "falta_medida") return false;
    if (f.campo && servicios.has(f.campo) && f.code === `falta_${f.campo}`) return false;
    const k = `${f.code}|${f.campo ?? ""}`;
    if (vistos.has(k)) return false;
    vistos.add(k);
    return true;
  });
  const propios = dudasSinResponder + piezasSinMedida + materialesPorResolver;
  return {
    clave: a.clave,
    grupo: a.grupo,
    etiqueta: a.etiqueta,
    num,
    comparteCon: a.comparte_con,
    sinAgregarMaterial: a.sin_agregar_material,
    piezas,
    dudas: a.dudas,
    presupuestos: a.presupuestos,
    letras: a.presupuestos.map((p) => p.letra),
    dudasSinResponder,
    materialesPorResolver,
    piezasSinMedida,
    bordeSinMedida,
    otrosFaltantes,
    pendientes: propios + (bordeSinMedida ? 1 : 0) + otrosFaltantes.length,
  };
}

export function pedidoFromApi(raw: PedidoApi): PedidoVM {
  const ambientes = raw.ambientes.map((a, i) => ambienteVM(a, i + 1));
  const d = raw.datos ?? {};
  const origen = d.obra?.origen ?? "brief";
  const base = {
    cliente: d.cliente ?? null,
    localidad: d.localidad ?? null,
    localidadPorDefecto: d.localidad_por_defecto === true,
    clienteDelPlano: d.cliente_del_plano === true,
    obra: d.obra?.valor ?? "",
    obraOrigen: origen,
    obraPlantilla: d.obra_plantilla ?? "",
  };
  const datos: DatosVM = {
    ...base,
    contacto: d.contacto ?? null,
    plazo: d.plazo ?? null,
    obra: obraMostrada(base),
    pendientes: d.pendientes ?? [],
  };
  return {
    raizId: raw.raiz_id,
    ambientes,
    datos,
    pendientesTotal: ambientes.reduce((s, a) => s + a.pendientes, 0) + datos.pendientes.length,
    nPresupuestos: new Set(ambientes.flatMap((a) => a.presupuestos.map((p) => p.id))).size,
  };
}

/** Presupuestos del pedido para «Revisar y generar»: uno por presupuesto, con su ambiente dueño. */
export interface FilaRevision {
  id: string;
  letra: string;
  material: string | null;
  ambienteEtiqueta: string;
  piezas: number;
  falta: boolean;
  /** Ambiente al que lleva «Completar» (el primero del grupo con algo por resolver). */
  irA: string;
}

export function filasRevision(p: PedidoVM): FilaRevision[] {
  const filas: FilaRevision[] = [];
  const vistos = new Set<string>();
  for (const a of p.ambientes) {
    if (a.comparteCon) continue;
    for (const pr of a.presupuestos) {
      if (vistos.has(pr.id)) continue;
      vistos.add(pr.id);
      // Un presupuesto puede llevar varios ambientes (un material, cocina y baño): se nombran todos.
      const grupos = new Set(p.ambientes.filter((x) => x.presupuestos.some((o) => o.id === pr.id)).map((x) => x.grupo));
      const suyos = p.ambientes.filter((x) => grupos.has(x.grupo));
      const pend = suyos.find((x) => x.pendientes > 0);
      filas.push({
        id: pr.id,
        letra: pr.letra,
        material: pr.material,
        ambienteEtiqueta: suyos.filter((x) => !x.comparteCon).map((x) => x.etiqueta).join(" + "),
        piezas: suyos.reduce((s, x) => s + x.piezas.length, 0),
        falta: !!pend,
        irA: (pend ?? a).clave,
      });
    }
  }
  return filas;
}
