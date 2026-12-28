/**
 * Avisos del vigía en el despiece (Paso 3): medidas que se ven raras. Dos estados:
 * amarillo (`info`) solo avisa; rojo (`confirmar`) bloquea la emisión hasta que el operador corrige la medida o la
 * confirma con el valor a la vista. Si el aviso apunta a una pieza, tocarlo lleva a su fila.
 */
"use client";

import React, { useState } from "react";
import { confirmarAnomalias } from "@/lib/api";
import { ApiError } from "@/lib/api/types";
import type { VigiaAlerta } from "@/lib/api/types";

interface Props {
  alertas: VigiaAlerta[];
  /** Lleva a la fila de la pieza (la misma acción que usa el resumen del despiece). */
  onGoToPiece?: (pieceId: string) => void;
  /** Sin `quoteId` no se puede confirmar: las alertas rojas se dibujan como aviso común. */
  quoteId?: string;
  /** Se llama tras confirmar (o si la alerta ya no era esa) para volver a pedir las alertas. */
  onRefresh?: () => void | Promise<void>;
}

const NUM = new Intl.NumberFormat("es-AR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** «24,00 m» o «3,00 × 2,00 m»; null si el valor no es un número o un par de números. */
export function medidaTexto(v: unknown): string | null {
  if (typeof v === "number" && Number.isFinite(v)) return `${NUM.format(v)} m`;
  if (Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "number" && Number.isFinite(x)))
    return `${NUM.format(v[0])} × ${NUM.format(v[1])} m`;
  return null;
}

function mensajeError(e: unknown): { texto: string; recargar: boolean } {
  if (e instanceof ApiError && e.code === "ANOMALIA_NO_ABIERTA")
    return { texto: "La medida cambió: actualicé el aviso. Revisala de nuevo.", recargar: true };
  if (e instanceof ApiError && e.code === "PRESUPUESTO_ENVIADO")
    return { texto: "El presupuesto ya fue enviado: no se puede confirmar.", recargar: false };
  return { texto: "No se pudo confirmar. Probá de nuevo.", recargar: false };
}

const PROPIOS: Record<string, { titulo: string; boton: string }> = {
  M2_FALTAN: { titulo: "Faltan m² respecto del plano", boton: "Confirmar así" },
  LECTURA_CONFLICTO: { titulo: "Las dos lecturas no coinciden", boton: "Confirmar así" },
};

function AlertaRoja({ a, quoteId, onGoToPiece, onRefresh }: { a: VigiaAlerta; quoteId: string } & Pick<Props, "onGoToPiece" | "onRefresh">) {
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cobrado = a.codigo === "COBRADO_DISTINTO";
  // En estos avisos `valor` no es la medida de una pieza: el texto ya lo dice todo.
  const propio = PROPIOS[a.codigo];
  const detectado = propio ? null : medidaTexto(a.valor);
  const maximo = propio ? null : medidaTexto(a.max);
  const confirmar = async () => {
    if (enviando || !a.clave) return;
    setEnviando(true);
    setError(null);
    try {
      await confirmarAnomalias(quoteId, [a.clave]);
      await onRefresh?.();
    } catch (e) {
      const m = mensajeError(e);
      setError(m.texto);
      if (m.recargar) await onRefresh?.();
    } finally {
      setEnviando(false);
    }
  };
  return (
    <div
      className="despiece-warning"
      role="group"
      data-testid="vigia-alerta"
      data-codigo={a.codigo}
      data-severidad="confirmar"
      style={{ borderColor: "var(--danger, #c0392b)", borderWidth: 1, borderStyle: "solid" }}
    >
      <strong>{propio?.titulo ?? (cobrado ? "Se cobra distinto del despiece confirmado" : "Medida fuera de lo habitual")}</strong>
      <div>{a.texto}</div>
      {(detectado || maximo) && (
        <div data-testid="vigia-detalle" style={{ fontSize: 13 }}>
          {detectado && <>Detectado: <b>{detectado}</b></>}
          {detectado && maximo && " · "}
          {maximo && <>Máximo habitual: {maximo}</>}
        </div>
      )}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
        {a.pieza_id && onGoToPiece && (
          <button type="button" className="btn" style={{ minHeight: 44 }} data-testid="vigia-corregir" onClick={() => onGoToPiece(a.pieza_id as string)}>
            Corregir medida
          </button>
        )}
        <button
          type="button"
          className="btn primary"
          style={{ minHeight: 44 }}
          data-testid="vigia-confirmar"
          disabled={enviando || !a.clave}
          onClick={() => void confirmar()}
        >
          {enviando ? "Confirmando…" : detectado ? `Confirmar ${detectado}` : cobrado ? "Confirmar y cobrar así" : propio?.boton ?? "Confirmar medida"}
        </button>
      </div>
      <div aria-live="polite" data-testid="vigia-confirmar-error" style={{ fontSize: 13, minHeight: error ? undefined : 0 }}>
        {error}
      </div>
    </div>
  );
}

export function VigiaAlertas({ alertas, onGoToPiece, quoteId, onRefresh }: Props) {
  if (!alertas.length) return null;
  return (
    <div data-testid="vigia-alertas">
      {alertas.map((a, i) => {
        const pieza = a.pieza_id;
        const key = `${a.codigo}-${pieza ?? a.ambiente ?? ""}-${i}`;
        if (a.severidad === "confirmar" && a.confirmada) {
          // Ya confirmada: queda como constancia discreta, sin pedir nada.
          return (
            <div key={key} data-testid="vigia-alerta-confirmada" data-codigo={a.codigo} style={{ fontSize: 13, opacity: 0.7 }}>
              ✓ Confirmada: {a.texto}
            </div>
          );
        }
        if (a.severidad === "confirmar" && quoteId && a.clave) {
          return <AlertaRoja key={key} a={a} quoteId={quoteId} onGoToPiece={onGoToPiece} onRefresh={onRefresh} />;
        }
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
