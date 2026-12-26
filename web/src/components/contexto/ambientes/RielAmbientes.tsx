"use client";

import type { AmbienteVM } from "@/lib/api/adapters/pedido-from-api";

export const REVISAR = "revisar";

interface Props {
  ambientes: AmbienteVM[];
  seleccionado: string;
  pendientesTotal: number;
  nPresupuestos: number;
  onSelect: (clave: string) => void;
}

export function RielAmbientes({ ambientes, seleccionado, pendientesTotal, nPresupuestos, onSelect }: Props) {
  return (
    <nav className="pa-rail" aria-label="Ambientes" data-testid="riel-ambientes">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", padding: "0 4px 6px" }}>
        <span className="pa-sub" style={{ fontSize: 13 }}>
          Ambientes
        </span>
        <span className={`pa-sub ${pendientesTotal ? "pa-warn" : "pa-ok"}`} data-testid="riel-total">
          {pendientesTotal ? `${pendientesTotal} por resolver` : "todo listo"}
        </span>
      </div>
      {ambientes.map((a) => {
        const on = a.clave === seleccionado;
        return (
          <button
            key={a.clave}
            type="button"
            className="pa-railbtn"
            data-testid={`riel-${a.clave}`}
            aria-current={on ? "step" : undefined}
            onClick={() => onSelect(a.clave)}
          >
            <span className={`pa-num${!on && a.pendientes === 0 ? " is-ok" : ""}`}>{a.num}</span>
            <span style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ fontSize: 14, fontWeight: 500 }}>{a.etiqueta}</span>
              <span style={{ display: "flex", gap: 4, flexWrap: "wrap", alignItems: "center" }}>
                {a.letras.map((l) => (
                  <span key={l} className="pa-chip">
                    {l}
                  </span>
                ))}
                <span className={`pa-sub ${a.pendientes ? "pa-warn" : "pa-ok"}`} data-testid={`riel-estado-${a.clave}`}>
                  · {a.pendientes ? `${a.pendientes} por resolver` : "listo"}
                </span>
              </span>
              {a.comparteCon && (
                <span className="pa-sub" data-testid={`riel-comparte-${a.clave}`}>
                  mismo presupuesto que {a.comparteCon.etiqueta}
                </span>
              )}
            </span>
          </button>
        );
      })}
      <button
        type="button"
        className="pa-railbtn is-review"
        data-testid="riel-revisar"
        aria-current={seleccionado === REVISAR ? "step" : undefined}
        onClick={() => onSelect(REVISAR)}
      >
        <span className="pa-num" aria-hidden="true">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M5 12l5 5L20 7" />
          </svg>
        </span>
        <span style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <span style={{ fontSize: 14, fontWeight: 500 }}>Revisar y generar</span>
          <span className="pa-sub">
            {nPresupuestos} presupuesto{nPresupuestos === 1 ? "" : "s"}
          </span>
        </span>
      </button>
    </nav>
  );
}
