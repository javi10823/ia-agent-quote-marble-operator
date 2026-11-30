/**
 * Resumen que Valentina muestra en el banner del Contexto.
 *
 * Cuando no hay un resumen propio del presupuesto, el backend devuelve una frase genérica
 * en primera persona («extraje los datos del brief — revisalos…»). Pegada al encabezado del
 * banner, la frase se repetía tres veces. Esa frase genérica cuenta como «sin resumen».
 */
export function usableBriefSummary(summary: string | null | undefined): string | null {
  const t = (summary ?? "").trim();
  if (!t) return null;
  if (/^extraje\b/i.test(t)) return null;
  return t;
}
