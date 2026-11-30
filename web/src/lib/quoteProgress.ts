/**
 * Hasta dónde llegó un presupuesto, para abrirlo donde corresponde y marcar los pasos hechos.
 *
 * - «validado» / «enviado» = ya se generó el PDF → todos los pasos están hechos.
 * - Con un monto calculado (y sin PDF todavía) → se abre en el Cálculo.
 * - Si no, en el Contexto.
 */
export type EntryStep = "contexto" | "calculo" | "pdf";

const DONE_STATUSES = new Set(["validated", "sent"]);

export function isFinished(status: string | null | undefined): boolean {
  return DONE_STATUSES.has(String(status ?? ""));
}

/** Paso donde se abre el presupuesto. */
export function entryStep(q: { status?: string | null; amount?: number | null }): EntryStep {
  if (isFinished(q.status)) return "pdf";
  if (typeof q.amount === "number" && q.amount > 0) return "calculo";
  return "contexto";
}

export function entryPath(q: { id: string; status?: string | null; amount?: number | null }): string {
  return `/quotes/${q.id}/${entryStep(q)}`;
}

/** Número del último paso hecho (1-5) según el estado; 0 si no se sabe. */
export function progressOrder(status: string | null | undefined): number {
  return isFinished(status) ? 5 : 0;
}
