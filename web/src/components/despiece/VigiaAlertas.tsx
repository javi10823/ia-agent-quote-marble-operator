/**
 * Avisos del vigía en el despiece (Paso 3): medidas que se ven raras. Solo avisan: no bloquean
 * «Confirmar y seguir» ni el PDF. Si el aviso apunta a una pieza, tocarlo lleva a su fila.
 */
"use client";

import React from "react";
import type { VigiaAlerta } from "@/lib/api/types";

interface Props {
  alertas: VigiaAlerta[];
  /** Lleva a la fila de la pieza (la misma acción que usa el resumen del despiece). */
  onGoToPiece?: (pieceId: string) => void;
}

export function VigiaAlertas({ alertas, onGoToPiece }: Props) {
  if (!alertas.length) return null;
  return (
    <div data-testid="vigia-alertas">
      {alertas.map((a, i) => {
        const pieza = a.pieza_id;
        const key = `${a.codigo}-${pieza ?? a.ambiente ?? ""}-${i}`;
        if (pieza && onGoToPiece) {
          return (
            <button
              key={key}
              type="button"
              className="despiece-warning"
              data-testid="vigia-alerta"
              data-codigo={a.codigo}
              data-pieza={pieza}
              onClick={() => onGoToPiece(pieza)}
              style={{
                display: "block",
                width: "100%",
                minHeight: 44,
                textAlign: "left",
                background: "transparent",
                cursor: "pointer",
                font: "inherit",
                fontSize: 13,
              }}
            >
              {a.texto}
            </button>
          );
        }
        return (
          <div
            key={key}
            className="despiece-warning"
            data-testid="vigia-alerta"
            data-codigo={a.codigo}
          >
            {a.texto}
          </div>
        );
      })}
    </div>
  );
}
