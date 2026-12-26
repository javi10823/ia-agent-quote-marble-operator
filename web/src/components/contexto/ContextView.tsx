/**
 * Container del paso 2 — coordina ContextForm + ChatPanel.
 *
 * Layout: el chrome [id]/layout.tsx renderea el children dentro de
 * `<div class="body no-chat">` (one-column padding). Acá montamos
 * un grid interno que alterna 1 col / 2 cols (1fr 480px) según el
 * panelState del chat. Así no necesitamos modificar el layout del
 * chrome (regla absoluta del PR #456).
 */
"use client";

import { Suspense, useEffect, useState } from "react";
import { useContextForm } from "@/lib/hooks/useContextForm";
import { useChatScoped } from "@/lib/hooks/useChatScoped";
import { usePedido } from "@/lib/hooks/usePedido";
import { getValentinaBriefSummary, IS_REAL_API } from "@/lib/api";
import { ReadPlansBanner } from "./ReadPlansBanner";
import { ContextForm, GROUPS } from "./ContextForm";
import { formatForDisplay } from "./ContextField";
import { ChatPanel } from "./ChatPanel";
import { PasoContexto } from "./ambientes/PasoContexto";
import {
  registerSnapshot,
  unregisterSnapshot,
  type AuditUiRenderSection,
} from "@/lib/audit-snapshot";

interface Props {
  quoteId: string;
}

export function ContextView({ quoteId }: Props) {
  const { context, state, error, fieldError, updateField, isDirty, editedCount } =
    useContextForm(quoteId);
  const chat = useChatScoped(quoteId, "contexto");
  // Vista nueva (por ambiente): solo si el backend la ofrece y la llave está prendida.
  // Solo si el backend dice «vieja» se muestra la pantalla de siempre. Mientras carga no se pinta
  // nada editable, y si el GET falla se avisa con «Reintentar» (no se cae a la vieja en silencio).
  const pedido = usePedido(quoteId);
  const chatOpen = chat.panelState !== "closed";
  // Texto que se carga en el chat al tocar «corregir con Valentina» en una fila: nombra el campo
  // y el valor actual, así Valentina sabe exactamente qué dato se corrige (no lo adivina).
  const [chatDraft, setChatDraft] = useState("");

  // Sprint 2.5 fix-up #2: banner Valentina deriva del lookup por quoteId
  // en BRIEF_SUMMARY_BY_QUOTE_ID (antes hardcodeado a Cueto-Heredia).
  const [briefSummary, setBriefSummary] = useState<string | null>(null);
  useEffect(() => {
    let aborted = false;
    const ctrl = new AbortController();
    getValentinaBriefSummary(quoteId, { signal: ctrl.signal })
      .then((s) => {
        if (!aborted) setBriefSummary(s);
      })
      .catch(() => {
        /* silent · summary es opcional */
      });
    return () => {
      aborted = true;
      ctrl.abort();
    };
  }, [quoteId]);

  // Sprint 4 audit-copy-3-layer-state · registra el snapshot 3-capa del paso 2
  // (ContextResponse del adapter + UI render) en el registry module-level para
  // que el 📋 del Topbar lo incluya. Se re-registra cuando `context` cambia
  // (load inicial + cada edit). El `uiRender` usa los MISMOS `GROUPS` y
  // `formatForDisplay` que el render real → matchea 1:1 lo que se ve. Cleanup
  // desregistra por quoteId (anti-stale al cambiar de quote).
  useEffect(() => {
    if (!context) return;
    const uiRender: AuditUiRenderSection[] = GROUPS.map((group) => ({
      title: group.title,
      fields: group.fields.map((f) => ({
        label: f.label,
        displayValue: formatForDisplay(context[f.name].value),
        origin: context[f.name].origin,
      })),
    }));
    registerSnapshot(quoteId, {
      step: "/contexto",
      contextResponse: context,
      uiRender,
    });
    return () => unregisterSnapshot(quoteId);
  }, [quoteId, context]);

  if (pedido.status === "nueva" && pedido.pedido) {
    return (
      <div
        data-testid="context-view"
        data-vista="ambientes"
        data-chat-open={chatOpen ? "true" : "false"}
        style={{
          display: "grid",
          gridTemplateColumns: chatOpen ? "1fr 480px" : "1fr",
          gap: 24,
          minHeight: 0,
        }}
      >
        <div style={{ minWidth: 0 }}>
          {IS_REAL_API && <ReadPlansBanner quoteId={quoteId} />}
          <Suspense fallback={null}>
            <PasoContexto
              pedido={pedido.pedido}
              p={pedido}
              onOpenChat={chat.open}
              chatOpen={chatOpen}
            />
          </Suspense>
        </div>
        {chatOpen && (
          <ChatPanel
            messages={chat.messages}
            panelState={chat.panelState}
            editedCount={0}
            onSend={chat.send}
            onClose={chat.close}
            initialDraft={chatDraft}
            onDraftUsed={() => setChatDraft("")}
          />
        )}
      </div>
    );
  }

  if (pedido.status === "error") {
    return (
      <div className="col" data-testid="pedido-error" role="alert">
        <div className="section-head">
          <h2>No pude cargar el contexto</h2>
        </div>
        <p style={{ fontSize: 13 }}>{pedido.errorCarga ?? "No se pudo cargar el contexto."}</p>
        <button type="button" className="pa-btn is-on" data-testid="pedido-reintentar" onClick={pedido.recargar}>
          Reintentar
        </button>
      </div>
    );
  }

  if ((state === "loading" && !context) || pedido.status === "loading") {
    return (
      <div className="col" data-testid="context-loading">
        <div className="section-head">
          <div>
            <div className="meta">Paso 2 de 5 · Contexto</div>
            <h2>Cargando contexto…</h2>
          </div>
        </div>
        <div className="ph-rows">
          <div className="skel long" />
          <div className="skel medium" />
          <div className="skel long" />
          <div className="skel short" />
          <div className="skel long" />
        </div>
      </div>
    );
  }

  if (state === "error" || !context) {
    return (
      <div className="col" data-testid="context-error">
        <div className="section-head">
          <h2>No pude cargar el contexto</h2>
        </div>
        <p className="font-mono" style={{ fontSize: 12, color: "var(--error)" }}>
          {error ?? "Error desconocido"}
        </p>
      </div>
    );
  }

  return (
    <div
      data-testid="context-view"
      data-vista="vieja"
      data-chat-open={chatOpen ? "true" : "false"}
      style={{
        display: "grid",
        gridTemplateColumns: chatOpen ? "1fr 480px" : "1fr",
        gap: 24,
        minHeight: 0,
      }}
    >
      <div style={{ minWidth: 0 }}>
        {IS_REAL_API && <ReadPlansBanner quoteId={quoteId} />}
        <ContextForm
          quoteId={quoteId}
          context={context}
          briefSummary={briefSummary}
          isDirty={isDirty}
          editedCount={editedCount}
          saving={state === "saving"}
          fieldError={fieldError}
          onUpdateField={updateField}
          onOpenChat={chat.open}
          chatOpen={chatOpen}
        />
      </div>
      {chatOpen && (
        <ChatPanel
          messages={chat.messages}
          panelState={chat.panelState}
          editedCount={editedCount}
          onSend={chat.send}
          onClose={chat.close}
          initialDraft={chatDraft}
          onDraftUsed={() => setChatDraft("")}
        />
      )}
    </div>
  );
}
