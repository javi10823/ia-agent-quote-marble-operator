"use client";

import type { PedidoApiDuda } from "@/lib/api";

interface Props {
  duda: PedidoApiDuda;
  onElegir: (valor: string) => void;
}

/** Una duda del ambiente (pileta, zócalo, anafe, borde) con sus opciones como botones de 44 px. */
export function FilaDuda({ duda, onElegir }: Props) {
  const respondida = duda.valor != null && duda.valor !== "";
  return (
    <div className="pa-row" data-testid={`duda-${duda.id}`} data-respondida={respondida ? "true" : "false"}>
      <span style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <span>{duda.etiqueta}</span>
        <span className={`pa-sub ${respondida ? "pa-ok" : "pa-warn"}`}>
          {!respondida ? "Falta responder" : duda.origen ? `Leído del ${duda.origen}` : "Respondido"}
        </span>
        {duda.aviso && <span className="pa-sub pa-warn" role="note">{duda.aviso}</span>}
      </span>
      <span role="group" aria-label={duda.etiqueta} style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {/* lo leído puede no estar entre las opciones (Johnson, 8 cm): se muestra igual */}
        {(respondida && !duda.opciones.includes(duda.valor!) ? [...duda.opciones, duda.valor!] : duda.opciones).map((o) => (
          <button
            key={o}
            type="button"
            className={`pa-btn${duda.valor === o ? " is-on" : ""}`}
            aria-pressed={duda.valor === o}
            data-testid={`opcion-${duda.id}-${o}`}
            onClick={() => onElegir(o)}
          >
            {o}
          </button>
        ))}
      </span>
    </div>
  );
}
