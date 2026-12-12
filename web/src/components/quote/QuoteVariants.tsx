/**
 * Variantes del presupuesto (multi-material) · selector en Topbar.
 *
 * Si el presupuesto tiene derivados (o es derivado de otro), muestra un
 * <select> con cada variante (material + total) para saltar entre ellas.
 * Sin variantes no renderiza nada. Los errores de red se ignoran: es una
 * ayuda de navegación, no puede romper la pantalla.
 */
"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { fetchComparePdf, listQuoteVariants, type QuoteVariant } from "@/lib/api";

export function variantLabel(v: QuoteVariant): string {
  const total = v.total_ars > 0 ? ` · $${Math.round(v.total_ars).toLocaleString("es-AR")}` : "";
  return `${v.material || "Sin material"}${total}`;
}

/** A qué paso se entra al cambiar de variante: si ya tiene total está calculada (cálculo); si no, todavía no pasó
 * por sus propios pasos y se empieza por el contexto (antes caía en un cálculo vacío). */
export function variantStep(v: QuoteVariant | undefined): "calculo" | "contexto" {
  return v && v.total_ars > 0 ? "calculo" : "contexto";
}

export function QuoteVariants({ quoteId }: { quoteId: string }) {
  const router = useRouter();
  const [variants, setVariants] = useState<QuoteVariant[]>([]);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfError, setPdfError] = useState(false);

  async function openComparePdf() {
    setPdfBusy(true);
    setPdfError(false);
    try {
      const blob = await fetchComparePdf(quoteId);
      window.open(URL.createObjectURL(blob), "_blank");
    } catch {
      setPdfError(true);
    } finally {
      setPdfBusy(false);
    }
  }

  useEffect(() => {
    const ctrl = new AbortController();
    listQuoteVariants(quoteId, { signal: ctrl.signal })
      .then(setVariants)
      .catch(() => setVariants([]));
    return () => ctrl.abort();
  }, [quoteId]);

  if (variants.length < 2) return null;

  // Presupuestos de una misma obra con distinto material no son alternativas: no se comparan.
  const mismaObra = variants.every((v) => v.quote_kind === "obra_material");

  return (
    <span className="qv">
    <label className="qv-label">
      Variantes
      <select
        className="qv-select"
        data-testid="quote-variants"
        value={quoteId}
        onChange={(e) => {
          if (e.target.value !== quoteId) {
            const v = variants.find((x) => x.id === e.target.value);
            router.push(`/quotes/${e.target.value}/${variantStep(v)}`);
          }
        }}
      >
        {variants.map((v) => (
          <option key={v.id} value={v.id}>
            {variantLabel(v)}
          </option>
        ))}
      </select>
    </label>
    {!mismaObra && (
    <button
      type="button"
      className="qv-btn"
      data-testid="quote-variants-pdf"
      disabled={pdfBusy}
      onClick={openComparePdf}
    >
      {pdfBusy ? "Generando…" : pdfError ? "Reintentar PDF" : "PDF comparativo"}
    </button>
    )}
    </span>
  );
}
