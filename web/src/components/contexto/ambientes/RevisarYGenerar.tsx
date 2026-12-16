"use client";

import { filasRevision, type PedidoVM } from "@/lib/api/adapters/pedido-from-api";
import type { Confirmacion } from "@/lib/hooks/usePedido";
import { REVISAR } from "./RielAmbientes";

interface Props {
  pedido: PedidoVM;
  confirmacion: Confirmacion;
  onIr: (clave: string) => void;
  onReintentar: () => void;
}

export function RevisarYGenerar({ pedido, confirmacion, onIr, onReintentar }: Props) {
  const filas = filasRevision(pedido);
  const c = confirmacion;
  const etiquetas = new Map(pedido.ambientes.map((a) => [a.clave, a.etiqueta]));
  // Cada faltante lleva al ambiente que dice el backend; los datos generales están en esta misma pantalla.
  const destino = (ambiente: string) => (etiquetas.has(ambiente) ? ambiente : REVISAR);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }} data-testid="revisar-y-generar">
      <h2 style={{ margin: 0, fontSize: 20, fontWeight: 500 }}>Revisar y generar</h2>
      <section className="pa-card" style={{ padding: "12px 22px", gap: 0 }} aria-label="Presupuestos">
        {filas.map((f) => (
          <div key={f.id} className="pa-row" style={{ justifyContent: "flex-start" }} data-testid={`revision-${f.letra}`} data-falta={f.falta ? "true" : "false"}>
            <span className="pa-letra">{f.letra}</span>
            <span style={{ flex: 1, minWidth: 200, display: "flex", flexDirection: "column", gap: 2 }}>
              <span>{f.material ?? "Sin material"}</span>
              <span className="pa-sub">
                {f.ambienteEtiqueta} · {f.piezas} pieza{f.piezas === 1 ? "" : "s"}
              </span>
            </span>
            <span className={`pa-pill ${f.falta ? "is-warn" : "is-ok"}`}>{f.falta ? "faltan datos" : "listo"}</span>
            {f.falta && (
              <button type="button" className="pa-btn" style={{ color: "var(--ink)" }} data-testid={`completar-${f.letra}`} onClick={() => onIr(f.irA)}>
                Completar
              </button>
            )}
          </div>
        ))}
      </section>

      {pedido.datos.pendientes.length > 0 && (
        <div role="status" className="pa-warn" style={{ fontSize: 13 }} data-testid="datos-faltan">
          Faltan datos generales: {pedido.datos.pendientes.join(", ")}. Completalos abajo.
        </div>
      )}

      {c.fase === "avisando" && (
        <div role="status" data-testid="confirmando" style={{ fontSize: 14 }}>
          Confirmando {Math.min(c.hechos + 1, c.total)} de {c.total}…
        </div>
      )}
      {c.fase === "validando" && (
        <div role="status" data-testid="confirmando" style={{ fontSize: 14 }}>
          Revisando que esté todo…
        </div>
      )}
      {c.fase === "error" && (
        <div role="alert" data-testid="confirmar-error" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <span className="pa-err">{c.mensaje}</span>
          {c.faltantes.length > 0 && (
            <ul style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 4 }}>
              {c.faltantes.map((f, i) => (
                <li key={`${f.quote_id}-${f.code}-${i}`} className="pa-warn" style={{ fontSize: 13 }}>
                  <button
                    type="button"
                    className="pa-btn"
                    style={{ color: "inherit", textAlign: "left", height: "auto", minHeight: 44 }}
                    data-testid={`faltante-${i}`}
                    onClick={() => onIr(destino(f.ambiente))}
                  >
                    {f.letra} · {etiquetas.get(f.ambiente) ?? f.ambiente}: {f.mensaje}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {c.total > 0 && (
            <span>
              <button type="button" className="pa-btn is-on" data-testid="reintentar" onClick={onReintentar}>
                Reintentar desde el {c.hechos + 1}
              </button>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
