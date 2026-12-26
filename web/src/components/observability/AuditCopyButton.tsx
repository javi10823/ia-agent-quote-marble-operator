/**
 * Sprint 4 audit-trail-copy · CTA persistente del topbar para copiar el
 * audit completo del quote actual al clipboard.
 *
 * Flow:
 *   1. Click → fetch `GET /api/quotes/{id}/audit-log` (real o mock según
 *      USE_REAL_API gate)
 *   2. Format con `formatAuditCopy()` → plain text estructurado
 *   3. navigator.clipboard.writeText() · try-catch con fallback gracioso
 *   4. State badge "Copiado ✓" durante 2000ms (patrón existente
 *      PdfSidebarGenerated.tsx · NO toast library)
 *
 * Visible solo cuando `quoteId` está disponible (Topbar lo recibe del
 * `[id]/layout.tsx` Server Component). En rutas sin quote contexto
 * (e.g., /quotes/new, /), el botón no se renderea.
 *
 * Reusa clase legacy `.ico-btn` del topbar. Cero CSS nuevo.
 */
"use client";

import { useState } from "react";
import {
  getAuditLog,
  getCalculationForQuote,
  getContextForQuote,
  getQuoteRaw,
  listPiecesForQuote,
  IS_REAL_API,
} from "@/lib/api";
import { formatQuoteReport } from "@/lib/utils/quote-report";
import { formatAuditCopy } from "@/lib/utils/format-audit-copy";
import { getSnapshot } from "@/lib/audit-snapshot";

interface Props {
  quoteId: string;
  /** Botón con texto («📋 Copiar para debug») para la barra de cada paso; sin esto es el ícono del topbar. */
  labeled?: boolean;
}

/** Copia al portapapeles; si la API moderna falla (Safari pierde el permiso tras esperar), usa el método viejo. */
async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* sigue con el método viejo */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;top:0;left:0;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

type CopyState = "idle" | "loading" | "copied" | "error";

export function AuditCopyButton({ quoteId, labeled = false }: Props) {
  const [state, setState] = useState<CopyState>("idle");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleClick = async () => {
    if (state === "loading") return;
    setState("loading");
    setErrorMsg(null);
    try {
      // Reporte completo en texto: pedido, brief/conversación, contexto, despiece, cálculo, desglose y audit.
      // Cada parte se pide por separado: si una falla, el resto igual se copia y el texto lo avisa.
      const errors: Record<string, string> = {};
      const grab = async <T,>(key: string, fn: () => Promise<T>): Promise<T | null> => {
        try {
          return await fn();
        } catch (e) {
          errors[key] = e instanceof Error ? e.message : "error";
          return null;
        }
      };
      const [detail, context, pieces, calculation, audit] = await Promise.all([
        IS_REAL_API ? grab("detail", () => getQuoteRaw(quoteId)) : Promise.resolve(null),
        grab("context", () => getContextForQuote(quoteId)),
        grab("pieces", () => listPiecesForQuote(quoteId)),
        grab("calculation", () => getCalculationForQuote(quoteId)),
        grab("audit", () => getAuditLog(quoteId)),
      ]);
      // Sprint 4 audit-copy-3-layer-state · snapshot del paso actual (si el paso lo registró).
      const snapshot = getSnapshot(quoteId);
      const auditText = audit ? formatAuditCopy(audit, { snapshot }) : null;
      const text = formatQuoteReport({
        detail,
        context: context as unknown as Record<string, { value: unknown; origin?: string }> | null,
        pieces,
        calculation,
        auditText,
        errors,
      });
      const ok = await copyText(text);
      if (!ok) throw new Error("El navegador no dejó copiar. Probá de nuevo.");
      setState("copied");
      setTimeout(() => setState("idle"), 2000);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "No se pudo cargar el audit";
      setErrorMsg(msg);
      setState("error");
      setTimeout(() => setState("idle"), 3000);
    }
  };

  const label =
    state === "loading"
      ? "…"
      : state === "copied"
        ? "✓ Copiado"
        : state === "error"
          ? "✗ Error"
          : labeled
            ? "📋 Copiar para debug"
            : "📋";

  const title =
    state === "error" && errorMsg
      ? `Error: ${errorMsg}`
      : "Copiar todo el presupuesto como texto (brief, contexto, despiece, cálculo y audit)";

  // Fix-up overflow: `.topbar .ico-btn` del shared CSS hardcodea
  // `width:32px; height:32px; display:grid; place-items:center`. Cuando
  // state cambia a "copied"/"error" el label se ensancha ("✓ Copiado")
  // y desborda el botón, montándose sobre el AuditToggle vecino. Inline
  // override en state expanded: ancho auto + padding horizontal para que
  // el botón crezca a contenido. En idle preservamos 32×32 del ico-btn.
  const isExpanded = state !== "idle";
  const expandedStyle: React.CSSProperties = isExpanded
    ? {
        width: "auto",
        minWidth: 32,
        padding: "0 10px",
        whiteSpace: "nowrap",
      }
    : {};

  if (labeled) {
    return (
      <button
        type="button"
        className="btn ghost sm"
        title={title}
        onClick={handleClick}
        data-testid="debug-copy-button"
        data-state={state}
        disabled={state === "loading"}
      >
        {state === "loading" ? "Copiando…" : label}
      </button>
    );
  }

  return (
    <button
      type="button"
      className="ico-btn"
      title={title}
      onClick={handleClick}
      data-testid="audit-copy-button"
      data-state={state}
      disabled={state === "loading"}
      style={expandedStyle}
    >
      <span style={{ fontSize: 13, lineHeight: 1, whiteSpace: "nowrap" }}>{label}</span>
    </button>
  );
}
