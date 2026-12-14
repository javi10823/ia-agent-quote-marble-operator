/**
 * Item de lista mobile (mockup 23). Cada item es un Link al detalle
 * (Sprint 2: detalle mobile no implementado · Sprint 4). En Sprint 2.5
 * navega al paso 2 contexto como el desktop.
 */
import Link from "next/link";
import { entryPath } from "@/lib/quoteProgress";
import type { DashboardQuote } from "@/lib/api";
import { StatusChip } from "./StatusChip";
import { VigiaMarca } from "./VigiaMarca";
import { SourceTag } from "./SourceTag";
import { formatAmount, formatM2, resolveQuoteSource } from "./format";

interface Props {
  quote: DashboardQuote;
  /** Modo «Seleccionar»: la tarjeta marca/desmarca en vez de abrir el presupuesto. */
  selecting?: { checked: boolean; onToggle: () => void };
}

export function QuoteListItem({ quote, selecting }: Props) {
  if (selecting) {
    return (
      <label
        className="mlist-item"
        data-testid={`mobile-item-${quote.id}`}
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          padding: "14px 16px",
          borderBottom: "1px solid var(--line)",
          cursor: "pointer",
        }}
      >
        <input
          type="checkbox"
          aria-label={`Seleccionar ${quote.client}`}
          data-testid={`select-${quote.id}`}
          checked={selecting.checked}
          onChange={selecting.onToggle}
          style={{ width: 20, height: 20, flex: "none" }}
        />
        <span style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 0 }}>
          <span style={{ fontSize: 14, color: "var(--ink)" }}>{quote.client}</span>
          <span className="font-mono" style={{ fontSize: 11, color: "var(--ink-mute)" }}>
            {quote.material} · {formatAmount(quote.amount, quote.currency)}
          </span>
        </span>
      </label>
    );
  }
  return (
    <Link
      href={entryPath(quote)}
      className="mlist-item"
      data-testid={`mobile-item-${quote.id}`}
      data-status={quote.status}
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 6,
        padding: "14px 16px",
        borderBottom: "1px solid var(--line)",
        color: "inherit",
        textDecoration: "none",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <SourceTag source={resolveQuoteSource(quote)} />
        <span>
          <StatusChip status={quote.status} />
          <VigiaMarca quote={quote} />
        </span>
      </div>
      <div style={{ fontSize: 14, color: "var(--ink)" }}>{quote.client}</div>
      <div className="font-mono" style={{ fontSize: 11, color: "var(--ink-mute)" }}>
        {quote.material} · {formatM2(quote.m2)}
      </div>
      <div className="font-mono" style={{ fontSize: 12, color: "var(--ink-soft)", marginTop: 2 }}>
        {formatAmount(quote.amount, quote.currency)}
      </div>
    </Link>
  );
}
