/**
 * Hook del Paso 2 por ambiente.
 *   - carga el pedido (GET /pedido): `vista:"vieja"` (lo dice el backend) → la pantalla de siempre;
 *     si la carga FALLA no se cae a la vieja en silencio: queda en "error" con «Reintentar»,
 *   - guarda con PATCH al tocar cada opción (se ve al instante y después manda lo que devuelve el backend),
 *   - cada escritura devuelve el pedido entero: se recarga con eso, nunca se arma a mano,
 *   - confirmar: valida todo junto, avisa a Valentina presupuesto por presupuesto (con avance y reintento)
 *     y pasa al despiece del primero.
 */
"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  addPedidoMaterial,
  addPedidoMedida,
  confirmarPedido,
  deletePedidoPresupuesto,
  enviarContextoConfirmado,
  getPedido,
  patchPedido,
  setPedidoMaterial,
  PedidoApiError,
  PedidoIncompletoError,
  type PedidoApi,
  type PedidoFaltanteConfirmar,
  type PedidoMedidaInput,
  type PedidoPatchInput,
  type PedidoServicio,
} from "../api";
import { pedidoFromApi, usaVistaNueva, type PedidoVM } from "../api/adapters/pedido-from-api";

export type PedidoStatus = "loading" | "nueva" | "vieja" | "error";

export interface Confirmacion {
  fase: "idle" | "validando" | "avisando" | "error";
  /** Cuántos presupuestos ya quedaron confirmados. */
  hechos: number;
  total: number;
  mensaje: string | null;
  faltantes: PedidoFaltanteConfirmar[];
}

const IDLE: Confirmacion = { fase: "idle", hechos: 0, total: 0, mensaje: null, faltantes: [] };

export type Resultado = { ok: true } | { ok: false; error: Error };

function mensajeDe(err: unknown): string {
  if (err instanceof PedidoApiError) {
    if (err.code === "ultimo_del_ambiente") return "Es el único material del ambiente: no se puede quitar.";
    if (err.code === "presupuesto_generado") return "Ese presupuesto ya tiene el PDF generado: no se puede quitar.";
    if (err.code === "demasiados_materiales") {
      const max = err.detail.maximo;
      return `Son demasiados materiales para un ambiente${max ? ` (máximo ${String(max)})` : ""}.`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : "No se pudo guardar. Probá de nuevo.";
}
export { mensajeDe as mensajePedido };

export function usePedido(quoteId: string) {
  const router = useRouter();
  const [raw, setRaw] = useState<PedidoApi | null>(null);
  const [status, setStatus] = useState<PedidoStatus>("loading");
  const [error, setError] = useState<string | null>(null);
  const [errorCarga, setErrorCarga] = useState<string | null>(null);
  const [recarga, setRecarga] = useState(0);
  const [saving, setSaving] = useState(0);
  const [confirmacion, setConfirmacion] = useState<Confirmacion>(IDLE);
  const cola = useRef<Promise<unknown>>(Promise.resolve());
  const pendientes = useRef(0);
  const vivo = useRef(true);
  const idsAConfirmar = useRef<string[]>([]);
  const primero = useRef<string>("");

  useEffect(() => {
    vivo.current = true;
    const ctrl = new AbortController();
    setStatus("loading");
    setErrorCarga(null);
    getPedido(quoteId, { signal: ctrl.signal })
      .then((r) => {
        if (!vivo.current) return;
        if (usaVistaNueva(r)) {
          setRaw(r);
          setStatus("nueva");
        } else {
          setStatus("vieja");
        }
      })
      .catch((err) => {
        if (!vivo.current || (err instanceof DOMException && err.name === "AbortError")) return;
        // 404 = este backend no ofrece la pantalla por ambiente: la de siempre.
        // Cualquier otra falla NO es «vieja»: se avisa y se puede reintentar.
        if (err instanceof PedidoApiError && err.status === 404) {
          setStatus("vieja");
          return;
        }
        setErrorCarga("No se pudo cargar el contexto. Revisá tu conexión y probá de nuevo.");
        setStatus("error");
      });
    return () => {
      vivo.current = false;
      ctrl.abort();
    };
  }, [quoteId, recarga]);

  const recargar = useCallback(() => setRecarga((n) => n + 1), []);

  const pedido: PedidoVM | null = useMemo(() => (raw ? pedidoFromApi(raw) : null), [raw]);

  /** Escribe de a una (en orden) y se queda con lo que devuelve el backend. */
  const escribir = useCallback(
    <T extends PedidoApi>(op: () => Promise<T>): Promise<Resultado & { data?: T }> => {
      pendientes.current += 1;
      setSaving((n) => n + 1);
      setError(null);
      const p = cola.current.then(async () => {
        try {
          const data = await op();
          pendientes.current -= 1;
          if (vivo.current && pendientes.current === 0) setRaw(data);
          return { ok: true as const, data };
        } catch (err) {
          pendientes.current -= 1;
          const e = err instanceof Error ? err : new Error(String(err));
          if (vivo.current) {
            setError(mensajeDe(e));
            // Se vuelve a lo que sabe el backend (deshace lo que se vio al instante).
            if (pendientes.current === 0)
              getPedido(quoteId)
                .then((r) => vivo.current && usaVistaNueva(r) && setRaw(r))
                .catch(() => undefined);
          }
          return { ok: false as const, error: e };
        } finally {
          if (vivo.current) setSaving((n) => n - 1);
        }
      });
      cola.current = p;
      return p;
    },
    [quoteId],
  );

  const responder = useCallback(
    (clave: string, servicio: PedidoServicio, valor: string | null) => {
      // Se ve al instante.
      setRaw((r) =>
        r
          ? {
              ...r,
              ambientes: r.ambientes.map((a) =>
                a.clave === clave
                  ? { ...a, dudas: a.dudas.map((d) => (d.servicio === servicio ? { ...d, valor } : d)) }
                  : a,
              ),
            }
          : r,
      );
      return escribir(() => patchPedido(quoteId, { ambientes: [{ clave, respuestas: { [servicio]: valor } }] }));
    },
    [quoteId, escribir],
  );

  const guardarDatos = useCallback(
    (datos: NonNullable<PedidoPatchInput["datos"]>) => escribir(() => patchPedido(quoteId, { datos })),
    [quoteId, escribir],
  );

  const agregarMaterial = useCallback(
    (clave: string, input: { material: string } | { copiar_de: string }) =>
      escribir(() => addPedidoMaterial(quoteId, clave, input)),
    [quoteId, escribir],
  );

  const elegirMaterial = useCallback(
    (presupuestoId: string, material: string) => escribir(() => setPedidoMaterial(quoteId, presupuestoId, material)),
    [quoteId, escribir],
  );

  const quitarMaterial = useCallback(
    async (presupuestoId: string) => {
      const r = await escribir(() => deletePedidoPresupuesto(quoteId, presupuestoId));
      // Si se borró el presupuesto de esta URL, seguimos en el que quedó.
      const actual = (r.ok && (r.data as { quote_id_actual?: string } | undefined)?.quote_id_actual) || null;
      if (r.ok && presupuestoId === quoteId && actual && actual !== quoteId)
        router.replace(`/quotes/${actual}/contexto`);
      return r;
    },
    [quoteId, escribir, router],
  );

  const cargarMedida = useCallback(
    (clave: string, medida: PedidoMedidaInput) => escribir(() => addPedidoMedida(quoteId, clave, medida)),
    [quoteId, escribir],
  );

  /** Avisa a Valentina de cada presupuesto desde `desde` (para reintentar donde quedó). */
  const avisar = useCallback(
    async (desde: number) => {
      const ids = idsAConfirmar.current;
      for (let i = desde; i < ids.length; i++) {
        setConfirmacion({ fase: "avisando", hechos: i, total: ids.length, mensaje: null, faltantes: [] });
        try {
          const rechazo = await enviarContextoConfirmado(ids[i]);
          if (rechazo) throw new Error(rechazo);
        } catch (err) {
          if (!vivo.current) return;
          setConfirmacion({
            fase: "error",
            hechos: i,
            total: ids.length,
            mensaje: `No se pudo confirmar el presupuesto ${i + 1} de ${ids.length}: ${
              err instanceof Error ? err.message : "error"
            }`,
            faltantes: [],
          });
          return;
        }
      }
      if (!vivo.current) return;
      setConfirmacion({ fase: "avisando", hechos: ids.length, total: ids.length, mensaje: null, faltantes: [] });
      router.push(`/quotes/${primero.current}/despiece`);
    },
    [router],
  );

  const confirmar = useCallback(async () => {
    setConfirmacion({ ...IDLE, fase: "validando" });
    try {
      await cola.current; // que no quede nada sin guardar
      const r = await confirmarPedido(quoteId, {});
      idsAConfirmar.current = r.presupuestos.map((p) => p.id);
      primero.current = r.primero || r.presupuestos[0]?.id || quoteId;
      await avisar(0);
    } catch (err) {
      if (!vivo.current) return;
      if (err instanceof PedidoIncompletoError) {
        setConfirmacion({
          fase: "error",
          hechos: 0,
          total: 0,
          mensaje: "Faltan datos para seguir. Completá los marcados.",
          faltantes: err.faltantes,
        });
      } else {
        setConfirmacion({ ...IDLE, fase: "error", mensaje: mensajeDe(err) });
      }
    }
  }, [quoteId, avisar]);

  /** Reintenta desde el presupuesto que falló (lo anterior ya quedó confirmado). */
  const reintentar = useCallback(() => {
    if (idsAConfirmar.current.length) return avisar(confirmacion.hechos);
    return confirmar();
  }, [avisar, confirmar, confirmacion.hechos]);

  return {
    status,
    pedido,
    raw,
    error,
    errorCarga,
    recargar,
    saving: saving > 0,
    confirmacion,
    responder,
    guardarDatos,
    agregarMaterial,
    elegirMaterial,
    quitarMaterial,
    cargarMedida,
    confirmar,
    reintentar,
  };
}
