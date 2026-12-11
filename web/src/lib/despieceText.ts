/**
 * Despiece entero como texto para copiar y pegar (planilla, chat, mail).
 *
 * Columnas separadas por tabulación: pegado en Excel o Google Sheets cae una pieza por fila, y en un
 * chat se lee como tabla. Largo y ancho van en cm, igual que la tabla de la pantalla.
 */
import { displayPieceNumber } from "@/lib/pieceNumber";
import { pieceM2Total, pieceM2Unit, piecesTotalM2, type Piece } from "@/lib/api/types";

const cm = (mm: number) => String(Math.round(mm) / 10).replace(".", ",");
const m2 = (n: number) => n.toFixed(2).replace(".", ",");
/** Un tab o salto de línea dentro de un nombre rompería las columnas. */
const clean = (s: string | undefined) => (s ?? "").replace(/[\t\r\n]+/g, " ").trim();

export function despieceToText(pieces: Piece[], warnings: string[] = []): string {
  const rows = [["#", "Pieza", "Largo (cm)", "Ancho (cm)", "Cant.", "m² unit.", "m² total", "A verificar"]];
  for (const p of pieces) {
    rows.push([
      displayPieceNumber(p.id),
      clean(p.label),
      cm(p.width_mm),
      cm(p.depth_mm),
      String(p.quantity),
      m2(pieceM2Unit(p)),
      m2(pieceM2Total(p)),
      p.needs_review ? clean(p.review_reason ?? "") || "Sí" : "",
    ]);
  }
  const lines = rows.map((r) => r.join("\t"));
  lines.push(`${pieces.length} ${pieces.length === 1 ? "pieza" : "piezas"} · ${m2(piecesTotalM2(pieces))} m²`);
  for (const w of warnings) lines.push(`⚠ ${clean(w)}`);
  return lines.join("\n");
}

/** Copia al portapapeles; con respaldo para páginas sin `navigator.clipboard` (http, webviews). */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* cae al respaldo */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}


/** Preguntas pendientes del despiece como texto plano numerado, listo para pegar en WhatsApp. */
export function questionsToWhatsapp(
  questions: Array<{
    question: string;
    options: Array<{ value: string; label: string }>;
    recommended: string | null;
  }>,
): string {
  if (questions.length === 0) return "";
  const lines = ["Hola, necesito confirmar estos puntos para terminar el presupuesto:", ""];
  questions.forEach((q, i) => {
    lines.push(`${i + 1}. ${q.question}`);
    for (const o of q.options) {
      lines.push(`   - ${o.label}${o.value === q.recommended ? " (lo habitual)" : ""}`);
    }
  });
  return lines.join("\n");
}
