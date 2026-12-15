/**
 * Paso 2 · Contexto por ambiente (vista nueva, detrás de la llave del backend).
 * Layout: riel de ambientes a la izquierda, el ambiente elegido a la derecha y los datos generales abajo.
 * El ambiente elegido vive en la URL (`?amb=<clave>`; `?amb=revisar` es «Revisar y generar»).
 */
"use client";

import { useCallback } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { PedidoVM } from "@/lib/api/adapters/pedido-from-api";
import type { usePedido } from "@/lib/hooks/usePedido";
import { AmbientePanel } from "./AmbientePanel";
import { DatosGenerales } from "./DatosGenerales";
import { RevisarYGenerar } from "./RevisarYGenerar";
import { REVISAR, RielAmbientes } from "./RielAmbientes";
import "./ambientes.css";

interface Props {
  pedido: PedidoVM;
  p: ReturnType<typeof usePedido>;
  onOpenChat: () => void;
  chatOpen: boolean;
}

export function PasoContexto({ pedido, p, onOpenChat, chatOpen }: Props) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const amb = search.get("amb");
  const ambientes = pedido.ambientes;
  const idxActual = ambientes.findIndex((a) => a.clave === amb);
  const enRevision = amb === REVISAR || ambientes.length === 0;
  // Un valor raro en la URL cae al primer ambiente.
  const idx = enRevision ? ambientes.length : idxActual >= 0 ? idxActual : 0;
  const seleccionado = enRevision ? REVISAR : ambientes[idx].clave;

  const ir = useCallback(
    (clave: string) => {
      const q = new URLSearchParams(search.toString());
      q.set("amb", clave);
      router.replace(`${pathname}?${q.toString()}`, { scroll: false });
    },
    [router, pathname, search],
  );

  const nombres = [...ambientes.map((a) => a.etiqueta), "Revisar y generar"];
  const anterior = idx > 0 ? nombres[idx - 1] : null;
  const claveDe = (i: number) => (i >= ambientes.length ? REVISAR : ambientes[i].clave);
  const total = pedido.pendientesTotal;
  const confirmando = p.confirmacion.fase === "validando" || p.confirmacion.fase === "avisando";

  // «Usar los de …»: el ambiente anterior que tiene materiales propios.
  const conMateriales = (() => {
    if (enRevision || ambientes[idx].comparteCon) return null;
    for (let i = idx - 1; i >= 0; i--) if (!ambientes[i].comparteCon && ambientes[i].grupo !== ambientes[idx].grupo) return ambientes[i];
    return null;
  })();

  return (
    <div className="pa-wrap" data-testid="paso-contexto" data-chat-open={chatOpen ? "true" : "false"}>
      <div className="section-head">
        <div>
          <div className="meta">Paso 2 de 5 · Contexto</div>
          <h2>Contexto por ambiente</h2>
        </div>
        <div className="right">
          {!chatOpen && (
            <button type="button" className="btn ghost" onClick={onOpenChat} data-testid="open-chat">
              Abrir chat con Valentina
            </button>
          )}
        </div>
      </div>
      <div style={{ color: "var(--ink-mute)", fontSize: 13 }} data-testid="resumen-pedido">
        {ambientes.length} ambiente{ambientes.length === 1 ? "" : "s"} · {pedido.nPresupuestos} presupuesto
        {pedido.nPresupuestos === 1 ? "" : "s"}
        {p.saving ? " · guardando…" : ""}
      </div>
      {p.error && (
        <div role="alert" className="pa-err" data-testid="pedido-error">
          {p.error}
        </div>
      )}

      <div className="pa-cols">
        <RielAmbientes
          ambientes={ambientes}
          seleccionado={seleccionado}
          pendientesTotal={total}
          nPresupuestos={pedido.nPresupuestos}
          onSelect={ir}
        />
        <div className="pa-main">
          {enRevision ? (
            <RevisarYGenerar pedido={pedido} confirmacion={p.confirmacion} onIr={ir} onReintentar={p.reintentar} />
          ) : (
            <AmbientePanel ambiente={ambientes[idx]} total={ambientes.length} anterior={conMateriales} p={p} />
          )}

          <div className="pa-nav">
            {anterior ? (
              <button type="button" className="pa-ghost" data-testid="amb-anterior" onClick={() => ir(claveDe(idx - 1))}>
                ← {anterior}
              </button>
            ) : (
              <span />
            )}
            {enRevision ? (
              <span style={{ display: "flex", flexDirection: "column", gap: 4, alignItems: "flex-end" }}>
                <button
                  type="button"
                  className="pa-primary"
                  data-testid="confirmar-pedido"
                  disabled={total > 0 || confirmando}
                  aria-describedby={total > 0 ? "confirmar-porque" : undefined}
                  onClick={p.confirmar}
                >
                  Confirmar y pasar a despiece →
                </button>
                {total > 0 && (
                  <span id="confirmar-porque" className="pa-sub pa-warn" data-testid="confirmar-porque">
                    Faltan {total} dato{total === 1 ? "" : "s"} para poder confirmar.
                  </span>
                )}
              </span>
            ) : (
              <button type="button" className="pa-primary" data-testid="amb-siguiente" onClick={() => ir(claveDe(idx + 1))}>
                Siguiente: {nombres[idx + 1]} →
              </button>
            )}
          </div>
        </div>
      </div>

      <DatosGenerales datos={pedido.datos} guardarDatos={p.guardarDatos} />
    </div>
  );
}
