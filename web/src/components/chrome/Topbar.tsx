/**
 * Topbar v2 — chrome shell.
 *
 * Barra superior de 56px con breadcrumb + status chip + ico-buttons.
 * Reusa clases legacy `.topbar`, `.crumbs`, `.right`, `.ico-btn`,
 * `.status-chip` de operator-shared.css.
 *
 * El engranaje lleva a Configuración. Sin botones de adorno: lo que no hace nada no se muestra.
 */
import Link from "next/link";
import { IS_REAL_API, type QuoteHeader } from "@/lib/api";
import { AuditToggle } from "@/components/observability/AuditToggle";
import { AuditCopyButton } from "@/components/observability/AuditCopyButton";
import { DeriveMaterialButton } from "@/components/quote/DeriveMaterialButton";
import { QuoteVariants } from "@/components/quote/QuoteVariants";
import { StatusChip } from "@/components/dashboard/StatusChip";
import { getQuoteCrumb } from "@/lib/qheadFallback";

interface TopbarProps {
  quote: QuoteHeader;
}

export function Topbar({ quote }: TopbarProps) {
  return (
    <div className="topbar">
      <div className="crumbs">
        <span>Presupuestos</span>
        <span className="sep">/</span>
        <span className="now">{getQuoteCrumb(quote)}</span>
      </div>

      <div className="right">
        {/* Sprint 4 derive-material-ui-wire · clonar quote con otro material.
            Disabled mientras quote.material esté vacío o "—". */}
        <QuoteVariants quoteId={quote.id} />
        <DeriveMaterialButton quoteId={quote.id} currentMaterial={quote.material} />

        {/* Sprint 4 audit-trail-copy · CTA Copiar audit del quote actual al
            clipboard. Persistente en TODOS los pasos del quote ([id]/layout
            provee `quote: QuoteHeader` con id). */}
        <AuditCopyButton quoteId={quote.id} />

        {/* Sprint 3 observability · audit toggle global (refactor decisión Javi C). */}
        {/* Maqueta: en producción no muestra nada con datos reales. */}
        {!IS_REAL_API && <AuditToggle />}

        {/* Status chip — `.status-chip.draft` (color amarillento muted) */}
        <StatusChip status={quote.status} />

        {/* Ajustes: lleva a Configuración. (La campana de notificaciones se sacó: no había nada detrás.) */}
        <Link href="/configuracion" className="ico-btn" aria-label="Configuración" title="Configuración" data-testid="topbar-settings">
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="3" />
            <path d="M19 12a7 7 0 00-.1-1.2l2-1.6-2-3.4-2.4 1a7 7 0 00-2-1.2L14 3h-4l-.5 2.6a7 7 0 00-2 1.2l-2.4-1-2 3.4 2 1.6A7 7 0 005 12c0 .4 0 .8.1 1.2l-2 1.6 2 3.4 2.4-1a7 7 0 002 1.2L10 21h4l.5-2.6a7 7 0 002-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2z" />
          </svg>
        </Link>
      </div>
    </div>
  );
}
