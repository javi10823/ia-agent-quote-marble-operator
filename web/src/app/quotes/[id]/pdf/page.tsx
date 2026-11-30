/**
 * Paso 5 · PDF preview · Sprint 4 paso-5-pdf-preview (mockup 18).
 *
 * Server Component que carga en paralelo: metadata del quote, calculation
 * del paso-4, contexto del paso-2 (para auto-fill de "Datos de envío"),
 * y trace del PDF. Todo con Bearer token SSR del PR #469.
 *
 * Fallback gracioso (lección Sprint 3): si alguna carga falla, degradamos
 * a placeholders en lugar de crashear el Server Component (idem fix-up
 * SSR del PR #464).
 */
import {
  getCalculationForQuote,
  getContextForQuote,
  getPdfGeneratedInfo,
  getPdfTrace,
  getPdfV2DiffData,
  getQuoteMetadata,
  listPiecesForQuote,
} from "@/lib/api";
import { getServerToken } from "@/lib/auth-server";
import { getEnvioSeed } from "@/lib/pdfFormat";
import { PdfView } from "@/components/pdf/PdfView";
import { PdfRetry } from "@/components/pdf/PdfRetry";

export default async function PdfPage({ params }: { params: { id: string } }) {
  const bearerToken = getServerToken();
  // Cargas en paralelo. `Promise.allSettled` evita que un fallo individual
  // rompa toda la página · degradamos campos faltantes.
  // Fix-up #1: agregamos `listPiecesForQuote` para las sub-filas `row-piece`
  // del PDF (template HTML del backend las renderea con cada pieza del despiece).
  // Sprint 4 paso-5-c-generado · agregamos `getPdfGeneratedInfo` que resuelve
  // canon cuando el quoteId termina en `-GENERATED` (trigger E2E) o cuando
  // el quote ya pasó por `triggerPdfGeneration` en esta sesión mock.
  // SSR-seedea el estado C para que el primer paint ya muestre el sidebar
  // generated en lugar del editable.
  // Sprint 4 paso-5-d-revision-v2 (mockup 21) · sufijo `-REVISING` SSR-seedea
  // el estado D · cargamos el diff data en paralelo cuando matchea.
  const isRevising = params.id.endsWith("-REVISING");
  // Sub-PR paso-5-pdf-real-wire: `getPdfGeneratedInfo` ahora pasa por real
  // wire (GET /api/quotes/{id} con extracción de pdf_url/excel_url). Sin
  // bearer en SSR el real wire falla con 401. El `-GENERATED`/`-REVISING`
  // suffix sigue funcionando en mocks (cero cambio de E2E) porque mocks
  // ignora el token.
  const [metaR, calcR, ctxR, traceR, piecesR, genR, diffR] = await Promise.allSettled([
    getQuoteMetadata(params.id, { bearerToken }),
    getCalculationForQuote(params.id, { bearerToken }),
    getContextForQuote(params.id, { bearerToken }),
    getPdfTrace(params.id),
    listPiecesForQuote(params.id, { bearerToken }),
    getPdfGeneratedInfo(params.id, { bearerToken }),
    isRevising ? getPdfV2DiffData(params.id) : Promise.resolve(null),
  ]);

  if (metaR.status === "rejected" || calcR.status === "rejected" || traceR.status === "rejected") {
    return (
      <div className="col" data-testid="pdf-error">
        <div className="section-head">
          <h2>No pude cargar el PDF preview</h2>
        </div>
        <p className="font-mono" style={{ fontSize: 12, color: "var(--error)" }}>
          {bearerToken
            ? "No se pudieron cargar los datos del presupuesto (quote, cálculo o detalle del PDF). Reintentá; si sigue igual, volvé al paso 4 y recalculá."
            : "Tu sesión venció o no llegó al servidor, por eso no se pudieron cargar los datos. Volvé a iniciar sesión (las sesiones duran alrededor de una hora)."}
        </p>
        <PdfRetry quoteId={params.id} sinSesion={!bearerToken} />
      </div>
    );
  }

  const quote = metaR.value;
  const calculation = calcR.value;
  const trace = traceR.value;
  const ctx = ctxR.status === "fulfilled" ? ctxR.value : null;
  const envioSeed = ctx
    ? getEnvioSeed({ cliente: ctx.cliente?.value ?? null, localidad: ctx.localidad?.value ?? null })
    : "";
  // Fix-up #1: piezas para sub-filas row-piece + tipologia para campo
  // "Proyecto" del grid cliente (template HTML del backend).
  const pieces = piecesR.status === "fulfilled" ? piecesR.value.pieces : [];
  // La obra (editable en /contexto) manda; después tipología, después cliente.
  const proyecto =
    (ctx?.project?.value && String(ctx.project.value)) ||
    (ctx?.tipologia?.value && String(ctx.tipologia.value)) ||
    quote.client ||
    "";

  // Sprint 4 paso-5 · `pdfDateIso` calculado server-side y pasado como
  // string al client → evita hydration mismatch por `new Date()` corriendo
  // con timestamps distintos en server vs client (T1 vs T2 difieren en ms
  // y pueden caer en segundos/minutos distintos → format dd.mm.yyyy puede
  // diferir en la frontera de día). El client lo parsea con `new Date(iso)`
  // que es determinístico.
  const pdfDateIso = new Date().toISOString();

  const initialGenerated = genR.status === "fulfilled" && genR.value !== null ? genR.value : null;

  const initialDiffData =
    isRevising && diffR.status === "fulfilled" && diffR.value !== null ? diffR.value : null;

  return (
    <PdfView
      quoteId={params.id}
      quote={quote}
      calculation={calculation}
      trace={trace}
      envioSeed={envioSeed}
      pdfDateIso={pdfDateIso}
      pieces={pieces}
      proyecto={proyecto}
      initialGenerated={initialGenerated}
      initialRevising={isRevising}
      initialDiffData={initialDiffData}
    />
  );
}
