/**
 * Container del paso 3 — coordina el state machine del despiece + chat scoped.
 *
 * Estados (mockups 04/05/06/16):
 *   - loading   → skeleton de filas + timeline corriendo (mockup 04-A en carga)
 *   - empty     → IA no propuso piezas → empty-hero (mockup 16 / 04-manual)
 *   - manual    → tabla vacía editable tras "Completar a mano"
 *   - A propuso → tabla de piezas + timeline done (mockup 04-A)
 *   - B editó   → ediciones en púrpura + banner recalculado (mockup 05)
 *   - C chat    → panel 480px enfocado en el paso o en una pieza (mockup 06)
 *
 * Layout: el chrome [id]/layout.tsx ya renderea el children dentro de
 * `.body.no-chat`. Acá montamos un grid interno que alterna 1col / 1fr 480px
 * según el chat (mismo patrón validado en ContextView del paso 2). NO se
 * toca el chrome ni el layout (reglas estrictas #2/#3).
 */
"use client";

import { RichText } from "@/components/chat/RichText";
import {
  PENDING_ACK,
  PENDING_PREFILL,
  clearPending,
  confirmTurn2,
  loadPending,
  pendingGreeting,
  savePending,
  type PendingInput,
} from "@/lib/pendingInput";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  getCalculationForQuote,
  getQuoteMetadata,
  patchQuoteFields,
  piecesTotalM2,
  sendDespieceFeedback,
  reopenContext,
  streamChat,
  IS_REAL_API,
  type Piece,
} from "@/lib/api";
import { useDespiece } from "@/lib/hooks/useDespiece";
import { useChatScoped } from "@/lib/hooks/useChatScoped";
import { DESPIECE_LOADING_TIMELINE } from "@/lib/mocks/canonicalQuote";
import { copyText, despieceToText } from "@/lib/despieceText";
import { DespieceTable } from "./DespieceTable";
import { DespieceTimeline } from "./DespieceTimeline";
import { DespieceEmptyState } from "./DespieceEmptyState";
import { DespieceChatPanel } from "./DespieceChatPanel";
import { DespieceEmptyChat } from "./DespieceEmptyChat";
import { RecoveryBlock } from "./RecoveryBlock";
import { DespieceSummaryPanel } from "./DespieceSummaryPanel";
import { VigiaAlertas } from "./VigiaAlertas";
import { SessionInfoBanner } from "./SessionInfoBanner";
import { CorrectionReason } from "./CorrectionReason";
import type { CorrectionAction } from "@/lib/despieceReasons";
import { IaAuditBanner } from "@/components/observability/IaAuditBanner";

interface Props {
  quoteId: string;
}

const SKELETON_COLS = ["sk-w-70", "sk-w-60", "sk-w-60", "sk-w-40", "sk-w-50", "sk-w-50"];

function NewPieceDefaults(): Omit<Piece, "id" | "origin" | "confidence" | "extracted_from"> {
  return {
    type: "encimera",
    label: "Pieza nueva",
    sublabel: "describí la pieza",
    width_mm: 1000,
    depth_mm: 600,
    quantity: 1,
    options: {},
  };
}

/** Salta a la fila de una pieza y la resalta 2 segundos. */
function goToPiece(pieceId: string) {
  const row = document.querySelector<HTMLElement>(`[data-testid="piece-row-${pieceId}"]`);
  if (!row) return;
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  const prev = row.style.outline;
  row.style.outline = "2px solid var(--warn)";
  window.setTimeout(() => {
    row.style.outline = prev;
  }, 2000);
}

export function DespieceView({ quoteId }: Props) {
  const router = useRouter();
  const {
    pieces,
    timeline,
    status,
    state,
    error,
    updatePiece,
    addPiece,
    deletePiece,
    regenerate,
    isDirty,
    editedCount,
    rejected,
    chatFlagged,
    warnings,
    alertas,
    refreshAlertas,
    summary,
    summaryCheck,
    answerQuestions,
  } = useDespiece(quoteId);

  const [focusedPieceId, setFocusedPieceId] = useState<string | null>(null);
  // Última corrección del operador, a la espera de su motivo (un clic, omitible).
  const [pendingReason, setPendingReason] = useState<{
    action: CorrectionAction;
    piece: Piece;
    after?: Partial<Piece>;
  } | null>(null);

  const dims = (p?: Partial<Piece>) =>
    p ? { width_mm: p.width_mm, depth_mm: p.depth_mm, quantity: p.quantity } : null;

  async function submitReason(reason: string) {
    const pending = pendingReason;
    setPendingReason(null);
    if (!pending) return;
    try {
      await sendDespieceFeedback(quoteId, {
        action: pending.action,
        reason,
        piece_id: pending.piece.id,
        piece_label: pending.piece.label,
        was_flagged: pending.piece.needs_review === true,
        before: pending.action === "add" ? null : dims(pending.piece),
        after: pending.action === "delete" ? null : dims({ ...pending.piece, ...pending.after }),
      });
    } catch {
      // El motivo es un extra: si falla no se interrumpe el trabajo del operador.
    }
  }
  const [manualMode, setManualMode] = useState(false);
  const [confirmRegen, setConfirmRegen] = useState(false);
  const [regenMenuOpen, setRegenMenuOpen] = useState(false);

  const chat = useChatScoped(quoteId, "despiece", focusedPieceId ?? undefined);
  const chatOpen = chat.panelState !== "closed";
  const focusedPiece = useMemo(
    () => pieces.find((p) => p.id === focusedPieceId) ?? null,
    [pieces, focusedPieceId],
  );

  const totalM2 = piecesTotalM2(pieces);

  // Confirmar despiece: manda `[DUAL_READ_CONFIRMED]{}` (backend usa el despiece
  // guardado), espera a que termine el turno y recién ahí navega a /calculo.
  // Si el cálculo sigue pendiente (Valentina pidió un dato) nos quedamos acá
  // con el chat abierto.
  const [confirming, setConfirming] = useState(false);
  const [reopeningContext, setReopeningContext] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  // Dato que Valentina pidió y falta para calcular: sobrevive a ir al Paso 2 y volver.
  const [pending, setPending] = useState<PendingInput | null>(null);
  const [replyMode, setReplyMode] = useState(false);
  useEffect(() => {
    setPending(loadPending(quoteId));
  }, [quoteId]);
  const [copied, setCopied] = useState<"ok" | "error" | null>(null);
  // Cliente y obra son obligatorios para calcular (regla de negocio): si faltan, se piden
  // acá mismo. Antes Valentina respondía «¿Cliente y proyecto?» detrás del panel de
  // ayuda y el despiece quedaba trabado sin dónde contestar (bug 03/12/2026).
  const [faltan, setFaltan] = useState<{ cliente: string; obra: string } | null>(null);
  const [guardandoFaltan, setGuardandoFaltan] = useState(false);
  // Evita setState / router.push si el usuario se fue de la vista mientras
  // esperábamos el stream o el cálculo.
  const mountedRef = useRef(true);
  useEffect(() => {
    // Se re-arma al montar: en StrictMode React monta, desmonta y vuelve a montar.
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  // Un turno del chat: drena el stream y devuelve lo que dijo Valentina.
  async function runChatTurn(message: string): Promise<string> {
    const reader = streamChat(quoteId, message, "despiece", { flow: true }).getReader();
    let failed = false;
    let text = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value && value.type === "text") text += value.content;
      if (value && (value.type === "error" || (value.type === "done" && value.error))) {
        failed = true;
      }
    }
    if (failed) throw new Error("No se pudo confirmar el despiece. Reintentá.");
    return text;
  }

  async function handleCopy() {
    const ok = await copyText(despieceToText(pieces, warnings));
    setCopied(ok ? "ok" : "error");
    setTimeout(() => setCopied(null), 2500);
  }

  async function handleConfirm() {
    setConfirming(true);
    setConfirmError(null);
    try {
      try {
        const meta = await getQuoteMetadata(quoteId);
        const sinCliente = meta.clientName !== undefined && !meta.clientName;
        const sinObra = meta.project !== undefined && !meta.project;
        if (sinCliente || sinObra) {
          if (!mountedRef.current) return;
          setFaltan({ cliente: meta.clientName ?? "", obra: meta.project ?? "" });
          setConfirming(false);
          return;
        }
      } catch {
        // Si no se puede leer el presupuesto, se sigue como antes.
      }
      // Turno 1: confirma las medidas. El agente responde con el resumen del
      // Paso 1 y pide confirmar las piezas (no calcula todavía).
      let valentinaText = await runChatTurn("[DUAL_READ_CONFIRMED]{}");
      let calc = await getCalculationForQuote(quoteId);
      if (!mountedRef.current) return;
      // Cálculo de edificios: el backend lo marca con este summary y nunca se
      // resuelve por chat; /calculo ya muestra el estado pending.
      if (calc.status === "pending" && !calc.bannerSummary.includes("edificios")) {
        // Turno 2: es la confirmación que el operador escribiría después del
        // resumen del Paso 1; con eso el agente corre calculate_quote.
        valentinaText =
          (await runChatTurn(confirmTurn2(loadPending(quoteId)?.answers ?? []))) ||
          valentinaText;
        calc = await getCalculationForQuote(quoteId);
        if (!mountedRef.current) return;
      }
      if (calc.status === "pending") {
        const question = valentinaText.trim();
        if (!question || calc.bannerSummary.includes("edificios")) {
          router.push(`/quotes/${quoteId}/calculo`);
          return;
        }
        // La pregunta queda a la vista en la barra, con un botón para contestarla en el chat.
        const shown = question.length > 600 ? `${question.slice(0, 600).trimEnd()}…` : question;
        const next: PendingInput = {
          question: shown,
          answers: [],
          createdAt: new Date().toISOString(),
        };
        savePending(quoteId, next);
        setPending(next);
        setConfirming(false);
        return;
      }
      clearPending(quoteId);
      setPending(null);
      router.push(`/quotes/${quoteId}/calculo`);
      // El encabezado (m², material) viene del server layout: sin refresh
      // mostraría los valores previos al cálculo.
      router.refresh();
    } catch (err) {
      if (!mountedRef.current) return;
      setConfirmError(err instanceof Error ? err.message : "Error al confirmar el despiece");
      setConfirming(false);
    }
  }

  async function guardarFaltanYConfirmar() {
    if (!faltan) return;
    setGuardandoFaltan(true);
    try {
      await patchQuoteFields(quoteId, {
        client_name: faltan.cliente.trim(),
        project: faltan.obra.trim(),
      });
      if (!mountedRef.current) return;
      setFaltan(null);
      router.refresh();
      await handleConfirm();
    } catch {
      if (mountedRef.current) setConfirmError("No se pudieron guardar cliente y obra. Reintentá.");
    } finally {
      if (mountedRef.current) setGuardandoFaltan(false);
    }
  }

  function openStepChat() {
    setFocusedPieceId(null);
    chat.open();
  }
  // «Responder en el chat»: abre el panel con el mensaje de Valentina ya escrito y la respuesta
  // precargada. Lo que escribe el operador se anota (sin modelo) y viaja con «Confirmar y seguir».
  function openReplyChat() {
    if (!pending) return;
    setFocusedPieceId(null);
    setReplyMode(true);
    chat.openWith(pendingGreeting(pending.question));
  }
  function sendFromPanel(text: string) {
    if (replyMode && pending) {
      const next = { ...pending, answers: [...pending.answers, text] };
      savePending(quoteId, next);
      setPending(next);
      chat.addLocalExchange(text, PENDING_ACK);
      return;
    }
    chat.send(text);
  }
  function openPieceChat(pieceId: string) {
    setFocusedPieceId(pieceId);
    chat.open();
  }
  function closeChat() {
    chat.close();
    setReplyMode(false);
    setFocusedPieceId(null);
  }

  // Sprint 3 error-states (mockup 17) · cuando hay un preset flagged en la
  // quote, abrimos el chat scoped automáticamente al mount con el preset
  // (sesión persistente intra-quote · decisión Javi E solo copy del banner).
  const flaggedAutoOpened = chatFlagged != null;
  useEffect(() => {
    if (flaggedAutoOpened && chat.panelState === "closed") {
      chat.open();
    }
    // chat es estable entre renders · solo dependemos del flag.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flaggedAutoOpened]);

  /* ── Loading ─────────────────────────────────────────────────────── */
  if (state === "loading") {
    return (
      <div className="col" data-testid="despiece-view" data-state="loading">
        <div className="section-head">
          <div>
            <div className="meta">Paso 3 de 5 · Despiece</div>
            <h2>Despiece de piezas</h2>
          </div>
        </div>
        <div className="ia-banner">
          <div className="vbubble" />
          <div className="text">
            <em>Valentina</em> está leyendo el plano para proponer las piezas.
            <div className="sub">
              Identifica el inventario en 4 pasadas · puede tardar unos segundos
            </div>
          </div>
        </div>
        {/* El avance paso a paso es de ejemplo: el backend no lo informa. */}
        {!IS_REAL_API && (
          <DespieceTimeline steps={DESPIECE_LOADING_TIMELINE} meta="4 pasadas" />
        )}
        <div className="etable cols-despiece mb-16" data-testid="despiece-loading">
          <div className="colh">
            <div>#</div>
            <div>Pieza</div>
            <div>Largo (cm)</div>
            <div>Ancho (cm)</div>
            <div>Cant.</div>
            <div>m² unit.</div>
            <div>m² total</div>
            <div />
          </div>
          {[0, 1, 2, 3, 4].map((i) => (
            <div className="row" key={i}>
              <div className="cell dim">R{i + 1}</div>
              {SKELETON_COLS.map((w, j) => (
                <div className="cell" key={j}>
                  <span className={`skel ${w}`} />
                </div>
              ))}
              <div className="cell action dim dim-40">⋯</div>
            </div>
          ))}
        </div>
        <div className="status-bar slow">
          <span className="vbubble" />
          <em>Valentina</em> está calculando las piezas…
          <span className="elapsed">leyendo el plano</span>
        </div>
      </div>
    );
  }

  /* ── Error ───────────────────────────────────────────────────────── */
  if (state === "error") {
    return (
      <div className="col" data-testid="despiece-view" data-state="error">
        <div className="section-head">
          <h2>No pude cargar el despiece</h2>
        </div>
        <p className="font-mono" style={{ fontSize: 12, color: "var(--error)" }}>
          {error ?? "Error desconocido"}
        </p>
      </div>
    );
  }

  /* ── Empty (IA falló, sin piezas, sin modo manual activado) ────────── */
  const isEmpty = pieces.length === 0 && status === "failed" && !manualMode;
  if (isEmpty) {
    return (
      <div className="col" data-testid="despiece-view" data-state="idle" data-status="failed">
        <div className="section-head">
          <div>
            <div className="meta">Paso 3 de 5 · Despiece</div>
            <h2>Despiece de piezas</h2>
          </div>
        </div>
        {warnings.map((w) => (
          <div key={w} className="despiece-warning" data-testid="despiece-warning">
            {w}
          </div>
        ))}
        <DespieceEmptyState
          onProcessWithAI={() => router.push(`/quotes/${quoteId}/contexto`)}
          onCompleteManual={() => setManualMode(true)}
        />
      </div>
    );
  }

  /* ── Rejected · mockup 15 ──────────────────────────────────────────── */
  if (rejected) {
    return (
      <div
        data-testid="despiece-view"
        data-state="rejected"
        style={{ display: "grid", gridTemplateColumns: "1fr 360px", gap: 24, minHeight: 0 }}
      >
        <div className="col">
          <div className="section-head">
            <div>
              <div className="meta">Paso 3 de 5 · Despiece</div>
              <h2>Despiece de piezas</h2>
            </div>
          </div>

          <IaAuditBanner quoteId={quoteId} />

          <div className="ia-banner error" data-testid="rejected-banner">
            <div className="vbubble" />
            <div className="text">
              Marina marcó este despiece como{" "}
              <strong>&ldquo;esto no me sirve&rdquo;</strong>.
              <div className="sub">Valentina toma nota y te ofrece tres caminos abajo</div>
            </div>
            <div className="actions">
              <button
                type="button"
                className="btn ghost sm"
                onClick={() => router.push(`/quotes/${quoteId}/calculo`)}
                data-testid="rejected-close"
              >
                Cerrar
              </button>
            </div>
          </div>

          <DespieceTable
            pieces={pieces}
            focusedPieceId={null}
            discarded
            onUpdatePiece={() => {}}
            onDeletePiece={() => {}}
            onOpenPieceChat={() => {}}
            onAddPiece={() => {}}
          />

          <RecoveryBlock
            traceId="q_8f2a"
            onPath={() => {
              /* Sprint 4 wire recovery */
            }}
            onFeedback={() => {
              /* Sprint 4 wire trace */
            }}
          />
        </div>

        <DespieceEmptyChat onOpenChat={openStepChat} />

        {chatOpen && (
          <DespieceChatPanel
            quoteId={quoteId}
            messages={chat.messages}
            panelState={chat.panelState}
            pieceCount={pieces.length}
            editedCount={editedCount}
            focusedPiece={focusedPiece}
            onSend={sendFromPanel}
            onClose={closeChat}
            composerPrefill={replyMode ? PENDING_PREFILL : ""}
          />
        )}
      </div>
    );
  }

  /* ── A / B / C / manual ────────────────────────────────────────────── */
  const showTimeline = timeline.length > 0 && status !== "failed";
  const symbolsCount = pieces.reduce((n, p) => n + (p.detected_symbols?.length ?? 0), 0);
  const faltantesContexto = summary?.contexto_incompleto ?? [];
  const contextoIncompleto = faltantesContexto.length > 0;
  const canConfirm =
    pieces.length > 0 && state !== "regenerating" && state !== "saving" && !confirming && !contextoIncompleto &&
    summaryCheck !== "loading" && summaryCheck !== "failed";

  async function completarContexto() {
    setReopeningContext(true);
    setConfirmError(null);
    try {
      // Presupuesto todavía sin confirmar el Paso 2: alcanza con ir al formulario.
      await reopenContext(quoteId).catch(() => undefined);
      router.push(`/quotes/${quoteId}/contexto`);
    } finally {
      setReopeningContext(false);
    }
  }

  return (
    <div
      data-testid="despiece-view"
      data-state={state}
      data-status={status}
      data-dirty={isDirty ? "true" : "false"}
      data-chat-open={chatOpen ? "true" : "false"}
      style={{
        // Sprint 3 paso-4 fix-up #2 · grid SIEMPRE 1fr. Chat es overlay fixed
        // (ver operator-shared.css §.chat). Aplica fix correlativo a despiece.
        display: "grid",
        gridTemplateColumns: "1fr",
        gap: 24,
        minHeight: 0,
      }}
    >
      <div className="col">
        <div className="section-head">
          <div>
            <div className="meta">Paso 3 de 5 · Despiece</div>
            <h2>Despiece de piezas</h2>
          </div>
          <div className="right">
            {/* Maqueta: en producción no hace nada (vacía la tabla en pantalla). */}
            {!IS_REAL_API && (confirmRegen ? (
              <div
                className="status-bar slow"
                style={{ margin: 0 }}
                data-testid="despiece-regen-confirm-bar"
              >
                Re-generar descarta la propuesta actual.
                <button
                  type="button"
                  className="btn ghost sm"
                  data-testid="despiece-regen-cancel"
                  onClick={() => setConfirmRegen(false)}
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  className="btn primary sm"
                  data-testid="despiece-regen-confirm"
                  onClick={() => {
                    setConfirmRegen(false);
                    setRegenMenuOpen(false);
                    setFocusedPieceId(null);
                    void regenerate("all");
                  }}
                >
                  Re-generar todo
                </button>
              </div>
            ) : isDirty ? (
              <div className="regen-wrap">
                <div className="regen-split">
                  <button
                    type="button"
                    className="main"
                    data-testid="despiece-regen-keep"
                    onClick={() => void regenerate("keep-edits")}
                  >
                    ↻ Re-generar no-editadas
                    <span className="count">{editedCount} quedan tuyas</span>
                  </button>
                  <button
                    type="button"
                    className="kebab"
                    aria-label="más opciones de re-generar"
                    onClick={() => setRegenMenuOpen((v) => !v)}
                  >
                    ⋮
                  </button>
                </div>
                {regenMenuOpen && (
                  <div className="regen-menu open">
                    <div
                      className="item danger"
                      role="button"
                      tabIndex={0}
                      data-testid="despiece-regen"
                      onClick={() => setConfirmRegen(true)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setConfirmRegen(true);
                        }
                      }}
                    >
                      Re-generar TODO el despiece
                      <span className="desc">
                        descarta {editedCount} cambios · pide confirmación
                      </span>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <button
                type="button"
                className="btn ghost sm"
                data-testid="despiece-regen"
                onClick={() => setConfirmRegen(true)}
              >
                ↻ Re-generar despiece
              </button>
            ))}
          </div>
        </div>

        {/* Sprint 3 observability · banner explicativo cuando audit on. */}
        <IaAuditBanner quoteId={quoteId} />

        {/* Sprint 3 error-states (mockup 17) · banner contexto sesión chat. */}
        {chatFlagged && <SessionInfoBanner context={chatFlagged.sessionContext} />}

        {/* Banner Valentina · pristine / dirty / focused */}
        <div
          className={`ia-banner${manualMode && pieces.length === 0 ? " muted" : ""}`}
          data-testid="despiece-banner"
        >
          <div className="vbubble" />
          <div className="text">
            {focusedPiece ? (
              <>
                Estoy enfocada en{" "}
                <strong className="t-accent">
                  {focusedPiece.id} · {focusedPiece.label}
                </strong>
                . Si querés validar otra pieza, abrí su chat desde la fila.
                <div className="sub">
                  El chat sólo ve esta pieza · al cerrar se borra el historial
                </div>
              </>
            ) : manualMode && pieces.length === 0 ? (
              <>
                <em>Valentina</em> está pausada. Cargá las piezas a mano con{" "}
                <strong>+ agregar pieza manualmente</strong>.
                <div className="sub">
                  Si querés que lo intente de nuevo, usá ↻ Re-generar arriba
                </div>
              </>
            ) : isDirty ? (
              <>
                Recalculé m² con tus{" "}
                <strong className="t-human">
                  {editedCount} ajuste{editedCount === 1 ? "" : "s"}
                </strong>
                . <em>Valentina</em> mantiene los símbolos detectados del plano.
                <div className="sub">
                  Tus ediciones quedan en púrpura · podés deshacer cualquiera
                </div>
              </>
            ) : (
              <>
                <em>Valentina</em> armó <strong>{pieces.length} piezas</strong> con la información del
                pedido (brief o plano).
                <div className="sub">
                  Valentina lee, no propone alternativas · click cualquier celda para editar
                </div>
              </>
            )}
          </div>
        </div>

        {showTimeline && (
          <DespieceTimeline
            steps={timeline}
            meta={`4 pasadas${symbolsCount > 0 ? ` · ${symbolsCount} símbolos detectados` : ""}`}
            title={
              isDirty ? (
                <>
                  Cómo <em>Valentina</em> leyó el plano
                </>
              ) : undefined
            }
          />
        )}

        {/* Mientras se confirma (2 turnos al agente) no se edita: el cálculo
            correría con las piezas viejas y el operador vería otra cosa. */}
        {pendingReason && (
          <CorrectionReason
            action={pendingReason.action}
            pieceLabel={pendingReason.piece.label}
            onPick={(code) => void submitReason(code)}
            onDismiss={() => setPendingReason(null)}
          />
        )}

        {summaryCheck === "loading" && (
          <div className="despiece-warning" role="status">
            Revisando si faltan datos del Paso 2…
          </div>
        )}
        {summaryCheck === "failed" && (
          <div className="despiece-warning" role="alert" data-testid="resumen-fallido">
            No pude revisar si faltan datos del Paso 2, así que todavía no se puede confirmar.{" "}
            <button
              type="button"
              className="btn ghost"
              data-testid="resumen-reintentar"
              onClick={() => void refreshAlertas()}
            >
              Reintentar
            </button>
          </div>
        )}

        {contextoIncompleto && (
          <section
            role="alert"
            className="missing-required"
            data-testid="despiece-contexto-incompleto"
            style={{ display: "grid", gap: 8 }}
          >
            <div className="mr-title">⚠ Faltan datos del Paso 2</div>
            <div className="mr-text">
              Para calcular necesito: {faltantesContexto.map((f) => f.etiqueta).join(", ")}. Hasta completarlos no se
              puede confirmar el despiece.
            </div>
            <div>
              <button
                type="button"
                className="btn primary"
                style={{ minHeight: 44 }}
                data-testid="completar-contexto"
                disabled={reopeningContext}
                onClick={() => void completarContexto()}
              >
                {reopeningContext ? "Abriendo…" : "Completar contexto"}
              </button>
            </div>
          </section>
        )}

        {summary && <DespieceSummaryPanel summary={summary} onGoToPiece={goToPiece} onAnswer={answerQuestions} busy={confirming || state === "saving"} />}

        <VigiaAlertas alertas={alertas} onGoToPiece={goToPiece} quoteId={quoteId} onRefresh={refreshAlertas} />

        {warnings.map((w) => (
          <div key={w} className="despiece-warning" data-testid="despiece-warning">
            {w}
          </div>
        ))}

        <div
          aria-busy={confirming}
          style={confirming ? { pointerEvents: "none", opacity: 0.6 } : undefined}
          data-testid="despiece-table-wrap"
        >
          <DespieceTable
            pieces={pieces}
            focusedPieceId={focusedPieceId}
            chatRefPieceId={chatFlagged?.pieceRefId}
            onUpdatePiece={(...a: Parameters<typeof updatePiece>) => {
              if (confirming) return undefined;
              const piece = pieces.find((p) => p.id === a[0]);
              const result = updatePiece(...a);
              // Una pieza agregada a mano recién creada no necesita motivo de edición.
              if (piece && piece.origin !== "AGREGADO_MANUAL") {
                setPendingReason({ action: "edit", piece, after: a[1] });
              }
              return result;
            }}
            onDeletePiece={(...a: Parameters<typeof deletePiece>) => {
              if (confirming) return undefined;
              const piece = pieces.find((p) => p.id === a[0]);
              const result = deletePiece(...a);
              if (piece) setPendingReason({ action: "delete", piece });
              return result;
            }}
            onOpenPieceChat={openPieceChat}
            onAddPiece={(ambiente) => {
              if (confirming) return;
              const nueva = NewPieceDefaults();
              // La fila nueva queda en la sección donde se tocó «agregar».
              if (ambiente) {
                nueva.ambiente = ambiente;
                nueva.ambiente_etiqueta = pieces.find((p) => p.ambiente === ambiente)?.ambiente_etiqueta;
              }
              void addPiece(nueva).then((created) => {
                if (created) setPendingReason({ action: "add", piece: created });
              });
            }}
          />
        </div>

        {manualMode && (
          <div className="status-bar manual" data-testid="despiece-status-manual">
            <span className="vbubble" />
            <strong>Modo manual</strong> · <em>Valentina</em> pausada
            <span className="hint-end">
              si querés que lo intente de nuevo, usá ↻ Re-generar arriba
            </span>
          </div>
        )}

        {faltan && (
          <div className="missing-required" role="alert" data-testid="confirm-missing">
            <div className="mr-title">
              ⚠ Faltan datos obligatorios para calcular:{" "}
              {[!faltan.cliente && "cliente", !faltan.obra && "obra"].filter(Boolean).join(" y ")}
            </div>
            <input
              className="input"
              aria-label="Cliente"
              placeholder="Cliente"
              data-testid="confirm-missing-cliente"
              value={faltan.cliente}
              onChange={(e) => setFaltan({ ...faltan, cliente: e.target.value })}
            />
            <input
              className="input"
              aria-label="Obra"
              placeholder="Obra / proyecto (ej. Cocina)"
              data-testid="confirm-missing-obra"
              value={faltan.obra}
              onChange={(e) => setFaltan({ ...faltan, obra: e.target.value })}
            />
            <button
              type="button"
              className="btn primary"
              data-testid="confirm-missing-save"
              disabled={!faltan.cliente.trim() || !faltan.obra.trim() || guardandoFaltan}
              onClick={guardarFaltanYConfirmar}
            >
              {guardandoFaltan ? "Guardando…" : "Guardar y confirmar →"}
            </button>
          </div>
        )}

        {(confirmError || pending) && (
          <div className="missing-required" role="alert" data-testid="confirm-error">
            <div className="mr-title">
              {pending ? "⚠ Valentina necesita un dato antes de calcular" : "⚠ Valentina necesita algo antes de seguir"}
            </div>
            <div className="mr-text">
              <RichText text={pending ? pending.question : (confirmError ?? "")} />
            </div>
            {pending && (
              <>
                <div className="mr-text" style={{ fontSize: 13 }}>
                  Respondeme esto por el chat y después apretá «Confirmar y seguir →».
                  {pending.answers.length > 0 && ` (Respuesta anotada: ${pending.answers.length})`}
                </div>
                <button
                  type="button"
                  className="btn primary"
                  data-testid="pending-reply-btn"
                  style={{ minHeight: 44 }}
                  onClick={openReplyChat}
                >
                  💬 Responder en el chat
                </button>
              </>
            )}
          </div>
        )}

        <div className="confirm-bar">
          <div className="summary" data-testid="despiece-summary">
            <strong>{pieces.length} piezas</strong> · {totalM2.toFixed(2)} m²
            {isDirty && (
              <>
                {" "}
                ·{" "}
                <strong className="t-human">
                  {editedCount} {editedCount === 1 ? "edición" : "ediciones"}
                </strong>{" "}
                tuyas
              </>
            )}
          </div>
          <button
            type="button"
            className="btn ghost"
            data-testid="despiece-copy"
            disabled={pieces.length === 0}
            onClick={handleCopy}
          >
            {copied === "ok" ? "✓ Copiado" : copied === "error" ? "No se pudo copiar" : "📋 Copiar despiece"}
          </button>
          <button
            type="button"
            className={`btn ghost${pending ? " chat-blink" : ""}`}
            data-testid="despiece-open-chat"
            data-pending={pending ? "true" : "false"}
            onClick={pending ? openReplyChat : openStepChat}
          >
            💬 Ayuda con esta sección
            {pending && (
              <span className="chat-badge" data-testid="pending-badge" aria-label="1 dato pendiente">
                1
              </span>
            )}
          </button>
          <button
            type="button"
            className="btn primary"
            data-testid="confirm-despiece"
            disabled={!canConfirm}
            onClick={handleConfirm}
          >
            {confirming ? "Confirmando…" : "Confirmar y seguir →"}
          </button>
        </div>
      </div>

      {chatOpen && (
        <DespieceChatPanel
          quoteId={quoteId}
          messages={chat.messages}
          panelState={chat.panelState}
          pieceCount={pieces.length}
          editedCount={editedCount}
          focusedPiece={focusedPiece}
          onSend={sendFromPanel}
          onClose={closeChat}
          flaggedPreset={chatFlagged}
          composerPrefill={replyMode ? PENDING_PREFILL : ""}
        />
      )}
    </div>
  );
}
