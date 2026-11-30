/**
 * Datos derivados de la pantalla PDF, compartidos por la carga del servidor y la del navegador
 * (así las dos arman exactamente lo mismo).
 */
import type { ContextResponse, QuoteHeader } from "@/lib/api";
import { getEnvioSeed } from "@/lib/pdfFormat";

export function derivePdfExtras(
  ctx: ContextResponse | null,
  quote: Pick<QuoteHeader, "client">,
): { envioSeed: string; proyecto: string } {
  const envioSeed = ctx
    ? getEnvioSeed({ cliente: ctx.cliente?.value ?? null, localidad: ctx.localidad?.value ?? null })
    : "";
  // La obra (editable en /contexto) manda; después tipología, después cliente.
  const proyecto =
    (ctx?.project?.value && String(ctx.project.value)) ||
    (ctx?.tipologia?.value && String(ctx.tipologia.value)) ||
    quote.client ||
    "";
  return { envioSeed, proyecto };
}
