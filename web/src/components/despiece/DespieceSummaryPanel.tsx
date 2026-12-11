/**
 * Resumen del despiece: qué detectó el agente, qué falta o está dudoso y qué sigue.
 * Lo arma el backend (`despiece_summary.py`); acá solo se muestra. Va arriba de la tabla.
 * Siempre abierto (se puede plegar a mano).
 */
"use client";

import type { DespieceSummary } from "@/lib/api/types";

interface Props {
  summary: DespieceSummary;
  onGoToPiece?: (pieceId: string) => void;
}

const LEVEL: Record<DespieceSummary["status"]["level"], { label: string; color: string }> = {
  listo: { label: "Listo para confirmar", color: "var(--ok)" },
  revisar: { label: "Hay puntos para revisar", color: "var(--warn)" },
  bloqueado: { label: "Faltan datos", color: "var(--error)" },
};

function fmt(n: number): string {
  return n.toFixed(2).replace(".", ",");
}

export function DespieceSummaryPanel({ summary, onGoToPiece }: Props) {
  const { detected: d, gaps, status } = summary;
  const level = LEVEL[status.level];
  const cards: Array<{ k: string; v: string }> = [
    { k: "Sectores", v: String(d.sectores) },
    { k: "Mesadas", v: String(d.mesadas) },
    { k: "Superficie", v: `${fmt(d.m2)} m²` },
    { k: "Zócalo", v: `${fmt(d.zocalo_ml)} ml` },
    { k: "Alzadas", v: `${fmt(d.alzada_ml)} ml` },
    { k: "Faldones", v: d.faldones ? `${d.faldones} · ${fmt(d.faldon_ml)} ml` : "0" },
  ];
  const ordered = [...gaps].sort(
    (a, b) => Number(b.severity === "bloqueante") - Number(a.severity === "bloqueante"),
  );

  return (
    <section
      aria-labelledby="despiece-summary-title"
      data-testid="despiece-summary-panel"
      data-level={status.level}
      style={{
        border: "1px solid var(--line, rgba(255,255,255,.12))",
        borderLeft: `4px solid ${level.color}`,
        borderRadius: 12,
        background: "var(--surface, transparent)",
        padding: "14px 18px",
        margin: "12px 0",
      }}
    >
      <details open>
        <summary
          style={{ cursor: "pointer", display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12, minHeight: 44 }}
        >
          <h3 id="despiece-summary-title" style={{ margin: 0, fontSize: 16 }}>
            Resumen del despiece
          </h3>
          <span
            data-testid="despiece-summary-status"
            style={{ color: level.color, fontWeight: 600, fontSize: 14 }}
          >
            {level.label}
          </span>
          <span style={{ color: "var(--ink-mute)", fontSize: 14 }} aria-live="polite">
            {status.next_action}
          </span>
        </summary>

        {gaps.length > 0 && (
          <div style={{ marginTop: 12 }}>
            <h4 style={{ margin: "0 0 8px", fontSize: 13, letterSpacing: ".06em", textTransform: "uppercase" }}>
              Qué falta o está dudoso ({gaps.length})
            </h4>
            <ul data-testid="despiece-summary-gaps" style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 6 }}>
              {ordered.map((g, i) => {
                const bloq = g.severity === "bloqueante";
                const inner = (
                  <>
                    <span style={{ color: bloq ? "var(--error)" : "var(--warn)", fontWeight: 600, flex: "none" }}>
                      {bloq ? "Falta" : "Revisar"}
                    </span>
                    <span style={{ textAlign: "left" }}>{g.reason}</span>
                  </>
                );
                return (
                  <li key={`${g.kind}-${g.piece_id ?? "x"}-${i}`} data-severity={g.severity}>
                    {g.piece_id && onGoToPiece ? (
                      <button
                        type="button"
                        onClick={() => onGoToPiece(g.piece_id as string)}
                        style={{ all: "unset", cursor: "pointer", display: "flex", gap: 10, minHeight: 44, alignItems: "center", width: "100%", boxSizing: "border-box" }}
                      >
                        {inner}
                      </button>
                    ) : (
                      <div style={{ display: "flex", gap: 10, minHeight: 32, alignItems: "center" }}>{inner}</div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        {gaps.length === 0 && (
          <p data-testid="despiece-summary-empty" style={{ margin: "12px 0 0", color: "var(--ink-mute)", fontSize: 14 }}>
            Sin dudas detectadas.
          </p>
        )}

        <div style={{ marginTop: 14 }}>
          <h4 style={{ margin: "0 0 8px", fontSize: 13, letterSpacing: ".06em", textTransform: "uppercase" }}>
            Qué detectó
          </h4>
          <dl
            data-testid="despiece-summary-detected"
            style={{ margin: 0, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: 10 }}
          >
            {cards.map((c) => (
              <div key={c.k} style={{ border: "1px solid var(--line, rgba(255,255,255,.12))", borderRadius: 10, padding: "8px 12px" }}>
                <dt style={{ fontSize: 12, color: "var(--ink-mute)" }}>{c.k}</dt>
                <dd style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>{c.v}</dd>
              </div>
            ))}
          </dl>
        </div>

        {status.preguntas > 0 && (
          <p data-testid="despiece-summary-questions-hint" style={{ margin: "12px 0 0", fontSize: 14, color: "var(--ink-mute)" }}>
            {status.preguntas} pregunta{status.preguntas === 1 ? "" : "s"} pendiente{status.preguntas === 1 ? "" : "s"} para el cliente o el taller.
          </p>
        )}
      </details>
    </section>
  );
}
