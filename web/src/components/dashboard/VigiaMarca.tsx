/**
 * Pastilla amarilla «Revisar» de la lista de presupuestos: el vigía encontró medidas o precios raros.
 * Solo avisa; no bloquea nada. No se muestra si no hay avisos.
 */
import React from "react";
import type { DashboardQuote } from "@/lib/api";

export function VigiaMarca({
  quote,
}: {
  quote: Pick<DashboardQuote, "id" | "alertas" | "alertasTexto">;
}) {
  if (!quote.alertas || quote.alertas <= 0) return null;
  return (
    <span
      className="vigia-marca"
      data-testid={`vigia-marca-${quote.id}`}
      title={quote.alertasTexto || "Hay medidas o precios para revisar"}
      style={{
        display: "inline-block",
        marginLeft: 6,
        padding: "1px 8px",
        borderRadius: 999,
        fontSize: 11,
        fontWeight: 600,
        background: "rgba(240, 192, 64, 0.16)",
        color: "#f0c040",
        border: "1px solid rgba(240, 192, 64, 0.45)",
        whiteSpace: "nowrap",
      }}
    >
      Revisar
    </span>
  );
}
