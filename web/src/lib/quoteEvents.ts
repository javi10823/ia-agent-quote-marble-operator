/**
 * Aviso de «este presupuesto cambió» para que el encabezado (estado, m²) y la barra de pasos se
 * vuelvan a leer sin recargar la página. Lo emiten las pantallas que guardan cambios (despiece,
 * opciones) y lo escucha QuoteHeaderLive.
 */
export const QUOTE_CHANGED = "quote:changed";

export function notifyQuoteChanged(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(QUOTE_CHANGED));
}
