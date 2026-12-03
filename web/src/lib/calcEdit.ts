/**
 * Helpers de la corrección a mano del cálculo (paso 4). Solo parsean y comparan lo que escribe el
 * operador; los totales los recalcula SIEMPRE el backend (nunca el cliente ni el modelo).
 */
import type { CalcLine } from "./api/types";

/** "1.234,56" · "1234,5" · "1234.5" → número; null si no es un número válido (≥ 0). */
export function parseLocaleNumber(raw: string): number | null {
  const t = raw.trim().replace(/\s/g, "");
  if (!t || !/^\d[\d.,]*$/.test(t)) return null;
  let normalized: string;
  if (t.includes(",")) {
    normalized = t.replace(/\./g, "").replace(",", ".");
  } else if (/^\d{1,3}(\.\d{3})+$/.test(t)) {
    normalized = t.replace(/\./g, ""); // "1.234" es mil doscientos treinta y cuatro
  } else {
    normalized = t;
  }
  const n = Number(normalized);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

/** Número con coma decimal y puntos de miles, hasta 2 decimales. */
export function formatNumberAr(n: number): string {
  return new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 }).format(n);
}

export function formatLineMoney(n: number, currency: "ARS" | "USD"): string {
  return currency === "USD" ? `USD ${formatNumberAr(Math.round(n))}` : `$${formatNumberAr(n)}`;
}

/** Valor tipeado si es válido y distinto del actual; null si no hay nada que guardar. */
export function changedValue(raw: string, current: number): number | null {
  const n = parseLocaleNumber(raw);
  return n !== null && n !== current ? n : null;
}

export function editedCount(lines: CalcLine[] | undefined): number {
  return (lines ?? []).filter((l) => l.edited).length;
}

/** Mensaje para el operador cuando falla una corrección. El `code` del ApiError trae el `detail` del backend. */
export function calcEditErrorMessage(err: unknown, fallback: string): string {
  const code = (err as { code?: string } | null)?.code;
  if (code === "presupuesto_enviado") {
    return "Este presupuesto ya fue enviado al cliente, así que no se puede corregir. Volvelo a «Generado» para editarlo y regenerá el PDF.";
  }
  return fallback;
}
