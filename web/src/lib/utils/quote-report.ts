/**
 * Reporte en texto plano de TODO un presupuesto (pedido, brief/conversación, contexto, despiece, cálculo,
 * desglose crudo y audit), para pegarlo fuera del sistema y validarlo. Cada sección es independiente: si una
 * falla se avisa en el texto y las demás se copian igual.
 */

export interface QuoteReportInput {
  detail?: Record<string, unknown> | null;
  context?: Record<string, { value: unknown; origin?: string }> | null;
  pieces?: unknown;
  calculation?: unknown;
  auditText?: string | null;
  errors?: Record<string, string>;
}

const json = (v: unknown) => JSON.stringify(v, null, 2);
const val = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : String(v));

function section(title: string, body: string): string {
  return `\n===== ${title} =====\n${body.trim() || "—"}\n`;
}

function conversation(detail: Record<string, unknown>): string {
  const webInput = (detail.web_input ?? {}) as Record<string, unknown>;
  const conv = (Array.isArray(webInput.conversation) ? webInput.conversation : detail.messages) as unknown;
  if (!Array.isArray(conv)) return "";
  return conv
    .map((m) => {
      const r = (m ?? {}) as { role?: string; content?: unknown };
      const text = typeof r.content === "string" ? r.content : json(r.content);
      return `${r.role === "user" ? "OPERADOR/CLIENTE" : "VALENTINA/BOT"}: ${text}`;
    })
    .join("\n\n");
}

export function formatQuoteReport(input: QuoteReportInput): string {
  const { detail, context, pieces, calculation, auditText, errors = {} } = input;
  const out: string[] = [`REPORTE DEL PRESUPUESTO · generado ${new Date().toLocaleString("es-AR")}`];
  const err = (k: string) => (errors[k] ? `(no se pudo cargar: ${errors[k]})` : "");

  if (detail) {
    out.push(
      section(
        "PEDIDO",
        [
          `ID: ${val(detail.id)}`,
          `Cliente: ${val(detail.client_name)}`,
          `Contacto: ${val(detail.client_phone)} · ${val(detail.client_email)}`,
          `Proyecto: ${val(detail.project)}`,
          `Material: ${val(detail.material)}`,
          `Localidad: ${val(detail.localidad)}`,
          `Estado: ${val(detail.status)} · Fuente: ${val(detail.source)}`,
          `Total ARS: ${val(detail.total_ars)} · Total USD: ${val(detail.total_usd)}`,
          `Creado: ${val(detail.created_at)}`,
          `Notas: ${val(detail.notes)}`,
        ].join("\n"),
      ),
    );
    // Con varios materiales cada presupuesto trae solo su parte: el pedido completo, tal como se escribió, va aparte.
    const bd = (detail.quote_breakdown ?? {}) as Record<string, unknown>;
    const original = typeof bd.brief_original === "string" ? bd.brief_original.trim() : "";
    if (original) out.push(section("BRIEF ORIGINAL (completo)", original));
    out.push(section("BRIEF / CONVERSACIÓN", conversation(detail)));
  } else out.push(section("PEDIDO", err("detail")));

  out.push(
    section(
      "CONTEXTO",
      context
        ? Object.entries(context)
            .map(([k, f]) => `${k}: ${val(f?.value)}${f?.origin ? `  [${f.origin}]` : ""}`)
            .join("\n")
        : err("context"),
    ),
  );
  out.push(section("DESPIECE", pieces ? json(pieces) : err("pieces")));
  out.push(section("CÁLCULO", calculation ? json(calculation) : err("calculation")));
  if (detail?.quote_breakdown) out.push(section("DESGLOSE CRUDO (quote_breakdown)", json(detail.quote_breakdown)));
  if (auditText) out.push(section("AUDIT", auditText));
  return out.join("");
}
