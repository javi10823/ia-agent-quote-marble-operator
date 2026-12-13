/**
 * Lista «Presupuestos que vas a generar» del Paso 2.
 *
 * Un pedido puede dar varios presupuestos (A, B, C…): cambian solo en el material. Acá se ve cuántos son, cuál es
 * cuál (con la misma letra en todos lados), cuál estás editando y cuáles quedan por completar. Los materiales
 * extra que agregás en el bloque de material aparecen como presupuestos nuevos, que se crean al confirmar.
 * Si el pedido es de un solo presupuesto y no hay extras, no se muestra nada.
 */
"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { listQuoteVariants, type QuoteVariant } from "@/lib/api";
import { variantStep } from "@/components/quote/QuoteVariants";

interface Props {
  quoteId: string;
  /** Material que tiene hoy este presupuesto en la pantalla (puede no estar guardado todavía). */
  materialActual: string;
  /** Materiales extra agregados en esta pantalla (todavía no existen como presupuesto). */
  extras: string[];
  variants: QuoteVariant[];
}

export const letra = (i: number) => String.fromCharCode(65 + (i % 26));

/** Los presupuestos del mismo pedido (incluido este). Vacío si el pedido tiene uno solo. */
export function useVariantes(quoteId: string): QuoteVariant[] {
  const [variants, setVariants] = useState<QuoteVariant[]>([]);
  useEffect(() => {
    const ctrl = new AbortController();
    listQuoteVariants(quoteId, { signal: ctrl.signal })
      .then(setVariants)
      .catch(() => setVariants([]));
    return () => ctrl.abort();
  }, [quoteId]);
  return variants;
}

/** El próximo presupuesto del pedido que todavía no está calculado (después de este, dando la vuelta). */
export function siguientePendiente(
  variants: QuoteVariant[],
  quoteId: string,
): { v: QuoteVariant; letra: string } | null {
  const i = variants.findIndex((x) => x.id === quoteId);
  if (i < 0 || variants.length < 2) return null;
  for (let k = 1; k < variants.length; k++) {
    const j = (i + k) % variants.length;
    if (!(variants[j].total_ars > 0)) return { v: variants[j], letra: letra(j) };
  }
  return null;
}

export function PresupuestosDelPedido({ quoteId, materialActual, extras, variants }: Props) {
  const router = useRouter();

  const total = variants.length + extras.length;
  if (variants.length < 2 && extras.length === 0) return null;
  // Con un solo presupuesto guardado (y extras nuevos), el actual es el primero.
  const lista: QuoteVariant[] = variants.length
    ? variants
    : [{ id: quoteId, material: materialActual, total_ars: 0, total_usd: 0, status: "" }];

  return (
    <section data-testid="presupuestos-pedido" style={{ display: "grid", gap: 6 }}>
      <div className="ctx-group-head">
        <span>Presupuestos que vas a generar ({total})</span>
        <span className="ctx-count">cambia solo el material</span>
      </div>
      {lista.map((v, i) => {
        const actual = v.id === quoteId;
        const material = (actual ? materialActual || v.material : v.material) || "";
        const calculado = v.total_ars > 0;
        return (
          <div
            key={v.id}
            data-testid={`presupuesto-${letra(i)}`}
            aria-current={actual ? "true" : undefined}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              flexWrap: "wrap",
              padding: "8px 10px",
              borderRadius: 8,
              border: `1px solid ${actual ? "var(--accent, #4ade80)" : "var(--line)"}`,
            }}
          >
            <strong style={{ width: 20 }}>{letra(i)}</strong>
            <span style={{ flex: "1 1 220px" }}>
              {v.project || "Presupuesto"}
              <span style={{ color: "var(--ink-mute)" }}> · {material || "elegí el material"}</span>
            </span>
            <span style={{ fontSize: 13, color: "var(--ink-mute)" }}>
              {actual ? "estás editando este" : calculado ? "calculado" : "por completar"}
            </span>
            {!actual && (
              <button
                type="button"
                className="btn"
                style={{ minHeight: 44 }}
                data-testid={`presupuesto-abrir-${letra(i)}`}
                onClick={() => router.push(`/quotes/${v.id}/${variantStep(v)}`)}
              >
                Abrir →
              </button>
            )}
          </div>
        );
      })}
      {extras.map((m, k) => {
        const i = lista.length + k;
        return (
          <div
            key={m}
            data-testid={`presupuesto-${letra(i)}`}
            style={{
              display: "flex",
              gap: 12,
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px dashed var(--line)",
            }}
          >
            <strong style={{ width: 20 }}>{letra(i)}</strong>
            <span style={{ flex: 1 }}>
              Mismas piezas<span style={{ color: "var(--ink-mute)" }}> · {m}</span>
            </span>
            <span style={{ fontSize: 13, color: "var(--ink-mute)" }}>
              nuevo · se crea al confirmar
            </span>
          </div>
        );
      })}
    </section>
  );
}
