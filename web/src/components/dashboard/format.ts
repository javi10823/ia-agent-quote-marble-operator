/**
 * Helpers de formateo del dashboard.
 *
 * Locale `es-AR`:
 *   - ARS: `$660.890` (separador miles con punto, sin decimales)
 *   - USD: `USD 1.538` (espacio, separador miles con punto)
 *   - m²:  `6,50 m²` (coma decimal · 2 decimales)
 */
import type { DashboardSource } from "@/lib/mocks/dashboardDataset";

export function formatARS(value: number): string {
  return `$${value.toLocaleString("es-AR", { maximumFractionDigits: 0 })}`;
}

export function formatUSD(value: number): string {
  return `USD ${value.toLocaleString("es-AR", { maximumFractionDigits: 0 })}`;
}

export function formatAmount(amount: number, currency: "ARS" | "USD"): string {
  return currency === "ARS" ? formatARS(amount) : formatUSD(amount);
}

export function formatM2(value: number): string {
  // El listado real no trae m²: se muestra un guion, sin el "m²" que quedaba partido en dos líneas.
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toLocaleString("es-AR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} m²`;
}

/**
 * Resuelve el canal de origen del presupuesto. Preferimos el campo
 * autoritativo `source` (Quote.source del backend); si falta (mocks legacy
 * o respuestas viejas) caemos al prefijo del id (`web-*` = web pública).
 */
export function resolveQuoteSource(quote: {
  source?: DashboardSource;
  id: string;
}): DashboardSource {
  if (quote.source === "web" || quote.source === "operator") return quote.source;
  return quote.id.startsWith("web-") ? "web" : "operator";
}

/** "hoy" / "hace 3 d"; con el dato faltante, un guion. */
export function formatActivity(days: number | undefined | null): string {
  if (typeof days !== "number" || !Number.isFinite(days)) return "—";
  if (days <= 0) return "hoy";
  return `hace ${days} d`;
}

/**
 * Agrupa los presupuestos por cliente y día de última actividad, en el orden en que aparece cada grupo.
 * Es solo cómo se muestran: un pedido de 4 presupuestos se ve como un bloque con su encabezado.
 */
export function agruparPorClienteYFecha<T extends { client: string; lastActivityDays?: number }>(
  quotes: ReadonlyArray<T>,
): Array<{ key: string; client: string; days: number | undefined; items: T[] }> {
  const grupos = new Map<
    string,
    { key: string; client: string; days: number | undefined; items: T[] }
  >();
  for (const q of quotes) {
    const key = `${q.client}|${q.lastActivityDays ?? ""}`;
    const g = grupos.get(key) ?? {
      key,
      client: q.client,
      days: q.lastActivityDays,
      items: [] as T[],
    };
    g.items.push(q);
    grupos.set(key, g);
  }
  return Array.from(grupos.values());
}
