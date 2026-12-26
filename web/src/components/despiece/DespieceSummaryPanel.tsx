/**
 * Resumen del despiece (Paso 3): qué hay que mirar antes de confirmar, en 5 segundos.
 * Lo arma el backend (`despiece_summary.py`, con tope de dudas y preguntas); acá solo se muestra.
 * Diseño: Claude Design, página «Paso 3 · Resumen del despiece». La tabla de piezas y el botón
 * «Confirmar y seguir» siguen abajo, sin cambios.
 */
"use client";

import { useRef, useState } from "react";
import { copyText, questionsToWhatsapp } from "@/lib/despieceText";
import type { DespieceSummary } from "@/lib/api/types";

export type PendingAnswer = { id: string; value: string; label?: string; detail?: string };

interface Props {
  summary: DespieceSummary;
  onGoToPiece?: (pieceId: string) => void;
  /** Aplica las respuestas (por código, sin releer el plano). Sin esto, las preguntas son de solo lectura. */
  onAnswer?: (answers: PendingAnswer[], note?: string) => Promise<void> | void;
  busy?: boolean;
}

const BORDER = "1px solid var(--line, rgba(255,255,255,.12))";
const card: React.CSSProperties = {
  border: BORDER,
  borderRadius: 14,
  background: "var(--surface, transparent)",
  padding: "16px 18px",
  display: "flex",
  flexDirection: "column",
  gap: 12,
  minWidth: 0,
};
const ghostBtn: React.CSSProperties = {
  minHeight: 44,
  padding: "0 14px",
  borderRadius: 10,
  cursor: "pointer",
  border: BORDER,
  background: "transparent",
  color: "inherit",
  font: "inherit",
  fontSize: 14,
  fontWeight: 600,
};

function fmt(n: number): string {
  return n.toFixed(2).replace(".", ",");
}

export function DespieceSummaryPanel({ summary, onGoToPiece, onAnswer, busy = false }: Props) {
  const { detected: d, gaps, status, questions } = summary;
  const assumed = summary.assumed ?? [];
  const notes = summary.notes ?? [];
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [details, setDetails] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [reviewed, setReviewed] = useState<Record<string, boolean>>({});
  const [openDetail, setOpenDetail] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);
  const noteRef = useRef<HTMLTextAreaElement>(null);

  const value = (qid: string): string | undefined =>
    overrides[qid] ?? questions.find((q) => q.id === qid)?.recommended ?? undefined;
  const missing = questions.filter((q) => value(q.id) === undefined);
  const changed =
    note.trim() !== "" || questions.some((q) => overrides[q.id] !== undefined && overrides[q.id] !== q.recommended);

  const visibleGaps = gaps.filter((g) => g.severity === "bloqueante" || !reviewed[g.kind]);
  const blocked = visibleGaps.some((g) => g.severity === "bloqueante");
  const pending = visibleGaps.length + (questions.length > 0 ? 1 : 0);
  const done = pending === 0;

  const headline = blocked
    ? "Faltan datos · completalos en la tabla"
    : done
      ? "Todo listo · Confirmá el despiece"
      : `Casi listo · ${pending} cosa${pending === 1 ? "" : "s"} antes de confirmar`;
  const dot = blocked ? "var(--error)" : done ? "var(--ok)" : "var(--warn)";

  async function apply() {
    if (!onAnswer || missing.length > 0) return;
    const answers: PendingAnswer[] = questions.map((q) => {
      const v = value(q.id) as string;
      const label = q.options.find((o) => o.value === v)?.label;
      const detail = details[q.id]?.trim();
      return { id: q.id, value: v, ...(label ? { label } : {}), ...(detail ? { detail } : {}) };
    });
    await onAnswer(answers, note.trim() || undefined);
    setOverrides({});
    setDetails({});
    setNote("");
  }
  async function copyQuestions() {
    if (await copyText(questionsToWhatsapp(questions))) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2500);
    }
  }

  const detectedLine = [
    `${d.mesadas} mesada${d.mesadas === 1 ? "" : "s"}`,
    `${fmt(d.m2)} m²`,
    `${fmt(d.zocalo_ml)} ml de zócalo`,
    ...(d.alzada_ml ? [`${fmt(d.alzada_ml)} ml de alzada`] : []),
    ...(d.faldones ? [`${d.faldones} faldón${d.faldones === 1 ? "" : "es"}`] : []),
  ].join(" · ");

  return (
    <section
      aria-labelledby="despiece-summary-title"
      data-testid="despiece-summary-panel"
      data-level={status.level}
      style={{ margin: "12px 0", display: "flex", flexDirection: "column", gap: 14 }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span aria-hidden="true" style={{ width: 12, height: 12, borderRadius: "50%", background: dot, flex: "none" }} />
          <h3 id="despiece-summary-title" data-testid="despiece-summary-status" style={{ margin: 0, fontSize: 20 }}>
            {headline}
          </h3>
        </div>
        <div data-testid="despiece-summary-detected" style={{ fontSize: 13, color: "var(--ink-mute)" }}>
          Detecté {detectedLine}
        </div>
      </div>

      {!done && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "flex-start" }}>
          {visibleGaps.length > 0 && (
            <div data-testid="despiece-summary-gaps" style={{ display: "grid", gap: 14, flex: "1 1 280px", minWidth: 0 }}>
              {visibleGaps.map((g) => {
                const bloq = g.severity === "bloqueante";
                return (
                  <section key={g.kind} style={card} data-severity={g.severity} aria-label={g.reason}>
                    <h4 style={{ margin: 0, fontSize: 16 }}>{g.reason}</h4>
                    <p style={{ margin: 0, fontSize: 14, color: "var(--ink-mute)" }}>
                      {bloq
                        ? "Completalas en la tabla: sin eso no se puede calcular."
                        : "Miralas en la tabla y, si están bien, marcalas como revisadas."}
                    </p>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                      {g.piece_ids.length > 0 && onGoToPiece && (
                        <button type="button" style={ghostBtn} onClick={() => onGoToPiece(g.piece_ids[0])}>
                          Ver piezas marcadas
                        </button>
                      )}
                      {!bloq && (
                        <button type="button" style={ghostBtn} onClick={() => setReviewed((r) => ({ ...r, [g.kind]: true }))}>
                          Ya las revisé
                        </button>
                      )}
                      {g.detail.length > 0 && (
                        <button
                          type="button"
                          aria-expanded={!!openDetail[g.kind]}
                          style={{ ...ghostBtn, border: 0, textDecoration: "underline", fontWeight: 500 }}
                          onClick={() => setOpenDetail((o) => ({ ...o, [g.kind]: !o[g.kind] }))}
                        >
                          {openDetail[g.kind] ? "Ocultar detalle" : "Ver detalle"}
                        </button>
                      )}
                    </div>
                    {openDetail[g.kind] && (
                      <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: "var(--ink-mute)", display: "grid", gap: 4 }}>
                        {g.detail.map((t, i) => (
                          <li key={i}>{t}</li>
                        ))}
                      </ul>
                    )}
                  </section>
                );
              })}
            </div>
          )}

          {questions.length > 0 && (
            <section style={{ ...card, flex: "2 1 380px" }} data-testid="despiece-summary-questions" aria-labelledby="despiece-q-title">
              <div>
                <h4 id="despiece-q-title" style={{ margin: 0, fontSize: 16 }}>
                  {questions.length} pregunta{questions.length === 1 ? "" : "s"} que cambia{questions.length === 1 ? "" : "n"} el precio
                </h4>
                <p style={{ margin: "4px 0 0", fontSize: 14, color: "var(--ink-mute)" }}>
                  Ya marqué la opción más común. Tocá otra solo si tu obra es distinta.
                </p>
              </div>
              {questions.map((q) => (
                <fieldset
                  key={q.id}
                  disabled={busy || !onAnswer}
                  data-testid={`despiece-summary-question-${q.id}`}
                  style={{ border: 0, margin: 0, padding: 0, display: "grid", gap: 8, minWidth: 0 }}
                >
                  <legend style={{ padding: 0, fontSize: 15, fontWeight: 600 }}>{q.question}</legend>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {q.options.map((o) => {
                      const sel = value(q.id) === o.value;
                      return (
                        <button
                          key={o.value}
                          type="button"
                          aria-pressed={sel}
                          data-testid={`despiece-summary-option-${q.id}-${o.value}`}
                          onClick={() => setOverrides((c) => ({ ...c, [q.id]: o.value }))}
                          style={{
                            minHeight: 44,
                            padding: "0 14px",
                            borderRadius: 999,
                            cursor: "pointer",
                            font: "inherit",
                            fontSize: 14,
                            border: `1.5px solid ${sel ? "var(--accent, #a9c1d6)" : "var(--line, rgba(255,255,255,.25))"}`,
                            background: sel ? "var(--accent, #a9c1d6)" : "transparent",
                            color: sel ? "#0f1318" : "inherit",
                          }}
                        >
                          {sel ? "✓ " : ""}
                          {o.label}
                          {o.value === q.recommended ? " · recomendada" : ""}
                        </button>
                      );
                    })}
                  </div>
                  {q.detail_placeholder && value(q.id) && (
                    <input
                      type="text"
                      value={details[q.id] ?? ""}
                      onChange={(e) => setDetails((x) => ({ ...x, [q.id]: e.target.value }))}
                      placeholder={q.detail_placeholder}
                      aria-label={`Detalle: ${q.label || q.question}`}
                      style={{ minHeight: 44, padding: "0 10px", borderRadius: 8, border: BORDER, background: "transparent", color: "inherit", font: "inherit", fontSize: 14, maxWidth: 360 }}
                    />
                  )}
                </fieldset>
              ))}

              {onAnswer && (
                <label style={{ display: "grid", gap: 6, fontSize: 14, fontWeight: 600 }}>
                  ¿Ninguna sirve? Contanos qué es
                  <textarea
                    ref={noteRef}
                    rows={2}
                    value={note}
                    maxLength={500}
                    onChange={(e) => setNote(e.target.value)}
                    data-testid="despiece-summary-note"
                    placeholder="Ej.: la isla tiene 0,65 m y patas solo del lado de la ventana"
                    style={{ width: "100%", boxSizing: "border-box", minHeight: 64, padding: "10px 12px", borderRadius: 10, border: BORDER, background: "transparent", color: "inherit", font: "inherit", fontSize: 14, fontWeight: 400, resize: "vertical" }}
                  />
                  <span style={{ fontSize: 12, fontWeight: 400, color: "var(--ink-mute)" }}>
                    Queda anotado para el taller junto a tus respuestas y no cambia el precio solo: lo revisa una persona.
                  </span>
                </label>
              )}

              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
                {onAnswer && (
                  <button
                    type="button"
                    onClick={() => void apply()}
                    disabled={busy || missing.length > 0}
                    data-testid="despiece-summary-apply-answers"
                    style={{ minHeight: 48, padding: "0 22px", borderRadius: 10, border: 0, cursor: busy || missing.length > 0 ? "not-allowed" : "pointer", opacity: busy || missing.length > 0 ? 0.5 : 1, background: "var(--accent, #a9c1d6)", color: "#0f1318", font: "inherit", fontWeight: 600, fontSize: 15 }}
                  >
                    {changed ? "Aplicar mis respuestas" : "Usar recomendadas"}
                  </button>
                )}
                {changed && (
                  <button type="button" style={ghostBtn} onClick={() => { setOverrides({}); setDetails({}); setNote(""); }}>
                    Volver a las recomendadas
                  </button>
                )}
                <button type="button" onClick={() => void copyQuestions()} data-testid="despiece-summary-copy-questions" style={{ ...ghostBtn, border: 0, textDecoration: "underline", fontWeight: 500 }}>
                  {copied ? "Copiado ✓" : "Copiar para WhatsApp"}
                </button>
              </div>
              {missing.length > 0 && (
                <p style={{ margin: 0, fontSize: 13, color: "var(--warn)" }}>Elegí una opción en cada pregunta para aplicar.</p>
              )}
              <p style={{ margin: 0, fontSize: 12, color: "var(--ink-mute)" }}>
                Se aplica al despiece armado, sin volver a leer el plano. Si el presupuesto estaba calculado, vuelve a revisión.
                {(summary.questions_hidden ?? 0) > 0 ? ` Quedan ${summary.questions_hidden} pregunta(s) más: se muestran al terminar estas.` : ""}
              </p>
            </section>
          )}
        </div>
      )}

      {done && (
        <p data-testid="despiece-summary-empty" style={{ margin: 0, fontSize: 14, color: "var(--ink-mute)" }}>
          Revisá las piezas de la tabla y confirmá con el botón de abajo.
        </p>
      )}

      {notes.length > 0 && (
        <p data-testid="despiece-summary-notes" style={{ margin: 0, fontSize: 14 }}>
          <strong>Nota para el taller:</strong> {notes.join(" · ")}
        </p>
      )}

      {assumed.length > 0 && (
        <div data-testid="despiece-summary-assumed" style={{ ...card, flexDirection: "row", alignItems: "center", flexWrap: "wrap", padding: "6px 8px 6px 18px", gap: 8 }}>
          <div style={{ flex: 1, minWidth: 200, fontSize: 14 }}>
            <strong>Asumí:</strong> {assumed.join(", ")}.
          </div>
          {onAnswer && questions.length > 0 && (
            <button type="button" style={{ ...ghostBtn, border: 0, textDecoration: "underline" }} onClick={() => noteRef.current?.focus()}>
              ¿Algo no es así? Dejá una nota
            </button>
          )}
        </div>
      )}
    </section>
  );
}
