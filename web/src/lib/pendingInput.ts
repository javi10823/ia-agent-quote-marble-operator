/**
 * Dato que Valentina necesita antes de calcular (paso 3, «Confirmar y seguir»).
 *
 * Se guarda en el navegador por presupuesto: así, si el operador va al Paso 2 y vuelve, el aviso
 * sigue ahí con la misma pregunta. Las respuestas que escribe en el chat se anotan acá (sin
 * llamar al modelo) y viajan con el próximo «Confirmar y seguir».
 */
export interface PendingInput {
  question: string;
  answers: string[];
  createdAt: string;
}

const key = (quoteId: string) => `pending-input:${quoteId}`;

function store(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function loadPending(quoteId: string): PendingInput | null {
  try {
    const raw = store()?.getItem(key(quoteId));
    if (!raw) return null;
    const p = JSON.parse(raw) as PendingInput;
    return p && typeof p.question === "string" && Array.isArray(p.answers) ? p : null;
  } catch {
    return null;
  }
}

export function savePending(quoteId: string, p: PendingInput): void {
  try {
    store()?.setItem(key(quoteId), JSON.stringify(p));
  } catch {
    /* sin almacenamiento: el aviso vive solo en pantalla */
  }
}

export function clearPending(quoteId: string): void {
  try {
    store()?.removeItem(key(quoteId));
  } catch {
    /* nada */
  }
}

/** Primer mensaje de Valentina al abrir el chat desde el aviso. */
export function pendingGreeting(question: string): string {
  return `Para calcular me falta esto:\n\n${question.trim()}\n\nContestame acá abajo, en un solo mensaje. Después cerrá este chat y apretá «Confirmar y seguir →».`;
}

export const PENDING_PREFILL = "Respuesta: ";

export const PENDING_ACK =
  "Anotado. Cerrá este chat y apretá «Confirmar y seguir →» para que calcule.";

/** Segundo turno del confirmar, con las respuestas del operador si las hay. */
export function confirmTurn2(answers: string[]): string {
  const base = "Confirmo las piezas y medidas. Seguí con el Paso 2.";
  const clean = answers.map((a) => a.replace(/^Respuesta:\s*/i, "").trim()).filter(Boolean);
  if (clean.length === 0) return base;
  return `${base} Respuestas del operador a lo que pediste: ${clean.join(" | ")}`;
}
