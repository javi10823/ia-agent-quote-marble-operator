/**
 * ContextForm — grid de los 11 campos del paso 2 (mockup 01-A / 02-B).
 *
 * Estructura:
 *   - section-head + botón "Abrir chat"
 *   - banner ia-banner (estado A) o muted (estado B con N editados)
 *   - 3 grupos (Cliente · Proyecto · Material) con .ctx-group-head
 *   - .etable.cols-220-1fr-140-60 con 1 .row por campo
 *   - confirm-bar inferior con CTA "Confirmar y continuar a despiece"
 */
"use client";

import { usableBriefSummary } from "@/lib/contextBanner";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { streamChat, IS_REAL_API, type ContextData, type ContextResponse } from "@/lib/api";
import { ContextField } from "./ContextField";

// Maqueta: en producción solo estos campos se guardan y llegan al cálculo.
// Los demás se muestran de solo lectura (se corrigen por el chat).

export interface FieldDef {
  name: keyof ContextData;
  label: string;
  hint: string;
  type?: "text" | "boolean";
}

export interface Group {
  title: string;
  fields: FieldDef[];
}

// Exportado (Sprint 4 audit-copy-3-layer-state): fuente única de la
// estructura secciones/labels · el snapshot de [UI RENDER] del audit copy
// la reusa para garantizar que matchee el render real.
export const GROUPS: Group[] = [
  {
    title: "Cliente",
    fields: [
      { name: "cliente", label: "Cliente", hint: "arquitecta / razón social" },
      { name: "contacto", label: "Contacto", hint: "teléfono / email" },
      { name: "localidad", label: "Localidad", hint: "obra · ciudad" },
      { name: "plazo", label: "Plazo de entrega", hint: "desde confirmación de medidas" },
    ],
  },
  {
    title: "Proyecto",
    fields: [
      { name: "project", label: "Obra / Proyecto", hint: "título del sector en el PDF" },
      { name: "tipologia", label: "Tipología", hint: "cocina, baño, mesa, etc." },
      { name: "tipo_obra", label: "Tipo de obra", hint: "define colocación + flete" },
      { name: "material", label: "Material", hint: "piedra o engineered" },
    ],
  },
  {
    title: "Detalles",
    fields: [
      { name: "pileta", label: "Pileta", hint: "tipo + origen" },
      { name: "zocalo", label: "Zócalo", hint: "contra pared · si/no + alto" },
      { name: "regrueso", label: "Frentín / Regrueso", hint: "borde frontal grueso" },
      { name: "anafe", label: "Anafe", hint: "define MO ANAFE en paso 3", type: "boolean" },
    ],
  },
];

interface Props {
  quoteId: string;
  context: ContextResponse;
  briefSummary: string | null;
  isDirty: boolean;
  editedCount: number;
  saving: boolean;
  fieldError?: string | null;
  onUpdateField: <K extends keyof ContextData>(key: K, value: ContextData[K]) => void;
  onOpenChat: () => void;
  /** Corregir un campo de solo lectura: abre el chat apuntando a ese campo. */
  chatOpen: boolean;
}

export function ContextForm({
  quoteId,
  context,
  briefSummary,
  isDirty,
  editedCount,
  saving,
  fieldError,
  onUpdateField,
  onOpenChat,
  chatOpen,
}: Props) {
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  // Cliente y obra son obligatorios para calcular: se avisa acá, antes del despiece.
  const faltan = [
    !String(context.cliente?.value ?? "").trim() && "Cliente",
    !String(context.project?.value ?? "").trim() && "Obra / Proyecto",
  ].filter(Boolean) as string[];

  // Sub-PR sprint-4/despiece-real-wire · cierra el gap del botón confirmar.
  // Antes: solo `router.push(/despiece)` · no triggereaba el segundo agent
  // call · `context_analysis_pending` quedaba sin promover a
  // `verified_context_analysis` · useDespiece mostraba status="failed".
  //
  // Ahora: POST /chat con prefijo `[CONTEXT_CONFIRMED]` (agent.py:1956
  // ya lo procesa) · drain del SSE para esperar persistencia · DESPUÉS
  // navegar a /despiece. Payload `{answers: []}` mínimo (text-only no
  // tiene pending_answers · agent las skip si _is_text_dispiece).
  async function handleConfirm() {
    setConfirming(true);
    setConfirmError(null);
    try {
      const payload = JSON.stringify({ answers: [] });
      const stream = streamChat(quoteId, `[CONTEXT_CONFIRMED]${payload}`, "contexto");
      const reader = stream.getReader();
      while (true) {
        const { done } = await reader.read();
        if (done) break;
      }
      router.push(`/quotes/${quoteId}/despiece`);
    } catch (err) {
      setConfirmError(err instanceof Error ? err.message : "Error al confirmar contexto");
      setConfirming(false);
    }
  }

  return (
    <div className="col" data-testid="context-form" data-state={isDirty ? "B" : "A"}>
      <div className="section-head">
        <div>
          <div className="meta">Paso 2 de 5 · Contexto</div>
          <h2>Contexto del presupuesto</h2>
        </div>
        <div className="right">
          {!chatOpen && (
            <button
              type="button"
              className="btn ghost"
              onClick={onOpenChat}
              data-testid="open-chat"
            >
              Abrir chat con Valentina
            </button>
          )}
        </div>
      </div>

      {/* Banner: cambia copy según pristine/dirty */}
      <div className={`ia-banner${isDirty ? " muted" : ""}`} data-testid="context-banner">
        <div className="vbubble" />
        <div className="text">
          {isDirty ? (
            <>
              Editaste {editedCount} campo{editedCount === 1 ? "" : "s"}.{" "}
              {IS_REAL_API
                ? "Los cambios se guardan al editar cada campo."
                : "Los cambios se aplican al cálculo del paso 3."}
              <div className="sub">
                Click en cualquier campo para seguir editando · ✏ marca los editados
              </div>
            </>
          ) : (
            <>
              {usableBriefSummary(briefSummary) ? (
                <>
                  <em>Valentina</em> extrajo del brief: {usableBriefSummary(briefSummary)}. Revisalo y editá lo que
                  haga falta.
                </>
              ) : (
                <>
                  <em>Valentina</em> extrajo los datos del brief. Revisalos y editá lo que haga
                  falta.
                </>
              )}
              <div className="sub">
                {IS_REAL_API
                  ? "Tocá cualquier campo para editarlo (Tab/Enter confirma · Esc cancela)."
                  : "Click en cualquier campo para editar · Tab/Enter confirma · Esc cancela"}
              </div>
            </>
          )}
        </div>
      </div>

      {fieldError && (
        <div
          role="alert"
          className="error-msg"
          data-testid="context-field-error"
          style={{ color: "var(--color-error, #c33)", fontSize: 13 }}
        >
          {fieldError}
        </div>
      )}

      {GROUPS.map((group) => (
        <div key={group.title}>
          <div className="ctx-group-head">
            <span>{group.title}</span>
            <span className="ctx-count">{group.fields.length} campos</span>
          </div>
          <div className="etable cols-220-1fr-140-60 mb-16">
            <div className="colh">
              <div>Campo</div>
              <div>Valor</div>
              <div>Origen</div>
              <div />
            </div>
            {group.fields.map((f) => (
              <ContextField
                key={f.name}
                name={f.name}
                label={f.label}
                hint={f.hint}
                type={f.type}
                maxLength={f.name === "project" ? 500 : undefined}
                field={context[f.name]}
                originLabel={
                  f.name === "project" && context.project.origin === "INFERIDO"
                    ? "SUGERIDO"
                    : undefined
                }
                onCommit={(value) => onUpdateField(f.name, value as ContextData[typeof f.name])}
              />
            ))}
          </div>
        </div>
      ))}

      {faltan.length > 0 && (
        <div className="missing-required" role="alert" data-testid="context-missing">
          <div className="mr-title">⚠ Faltan datos obligatorios para seguir: {faltan.join(" y ")}</div>
          <div className="mr-text">Completalos en la tabla de arriba (tocá el campo para editarlo).</div>
        </div>
      )}

      <div className="confirm-bar">
        <div className="summary">
          {saving ? (
            <span className="font-mono" style={{ fontSize: 12 }}>
              guardando…
            </span>
          ) : isDirty ? (
            <>
              <strong>{editedCount}</strong> campo{editedCount === 1 ? "" : "s"} editado
              {editedCount === 1 ? "" : "s"} · listo para despiece
            </>
          ) : (
            <>Contexto extraído por Valentina · listo para despiece</>
          )}
        </div>
        <button
          type="button"
          className="btn primary"
          data-testid="confirm-context"
          onClick={handleConfirm}
          disabled={confirming || saving || faltan.length > 0}
          title={faltan.length > 0 ? `Falta: ${faltan.join(" y ")}` : undefined}
        >
          {confirming ? "Confirmando…" : "Confirmar y continuar a despiece →"}
        </button>
        {confirmError && (
          <div
            className="error-msg"
            data-testid="confirm-context-error"
            style={{ color: "var(--color-error, #c33)", marginTop: 8, fontSize: 13 }}
          >
            {confirmError}
          </div>
        )}
      </div>
    </div>
  );
}
