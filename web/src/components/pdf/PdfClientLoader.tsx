/**
 * Carga de la pantalla PDF desde el navegador.
 *
 * La pantalla se arma normalmente en el servidor con el token de la cookie de Vercel, que dura
 * ~1 hora. Si venció (o no llegó), antes todo fallaba con «No pude cargar el PDF preview» aunque la
 * sesión del navegador siguiera válida. Acá se piden los mismos datos desde el navegador, donde sí
 * hay sesión, y se muestra la misma pantalla. Solo si tampoco así se puede, se pide iniciar sesión.
 */
"use client";

import { useEffect, useState } from "react";
import {
  getCalculationForQuote,
  getContextForQuote,
  getPdfGeneratedInfo,
  getPdfTrace,
  getQuoteMetadata,
  listPiecesForQuote,
  type CalculationResult,
  type Piece,
  type PdfGeneratedInfo,
  type PdfTrace,
  type QuoteHeader,
} from "@/lib/api";
import { derivePdfExtras } from "@/lib/pdfPageData";
import { PdfRetry } from "./PdfRetry";
import { PdfView } from "./PdfView";

interface Loaded {
  quote: QuoteHeader;
  calculation: CalculationResult;
  trace: PdfTrace;
  pieces: Piece[];
  envioSeed: string;
  proyecto: string;
  generated: PdfGeneratedInfo | null;
}

export function PdfClientLoader({ quoteId }: { quoteId: string }) {
  const [state, setState] = useState<"loading" | "error" | Loaded>("loading");

  useEffect(() => {
    let cancelled = false;
    setState("loading");
    Promise.allSettled([
      getQuoteMetadata(quoteId),
      getCalculationForQuote(quoteId),
      getContextForQuote(quoteId),
      getPdfTrace(quoteId),
      listPiecesForQuote(quoteId),
      getPdfGeneratedInfo(quoteId),
    ]).then(([metaR, calcR, ctxR, traceR, piecesR, genR]) => {
      if (cancelled) return;
      if (metaR.status === "rejected" || calcR.status === "rejected" || traceR.status === "rejected") {
        setState("error");
        return;
      }
      const ctx = ctxR.status === "fulfilled" ? ctxR.value : null;
      const { envioSeed, proyecto } = derivePdfExtras(ctx, metaR.value);
      setState({
        quote: metaR.value,
        calculation: calcR.value,
        trace: traceR.value,
        pieces: piecesR.status === "fulfilled" ? piecesR.value.pieces : [],
        envioSeed,
        proyecto,
        generated: genR.status === "fulfilled" ? genR.value : null,
      });
    });
    return () => {
      cancelled = true;
    };
  }, [quoteId]);

  if (state === "loading") {
    return (
      <div className="col" data-testid="pdf-loading">
        <div className="section-head">
          <h2>Cargando el PDF…</h2>
        </div>
      </div>
    );
  }
  if (state === "error") {
    return (
      <div className="col" data-testid="pdf-error">
        <div className="section-head">
          <h2>No pude cargar el PDF preview</h2>
        </div>
        <p className="font-mono" style={{ fontSize: 12, color: "var(--error)" }}>
          Tu sesión venció o no se pudieron traer los datos del presupuesto. Volvé a iniciar sesión; si
          sigue igual, volvé al paso 4 y recalculá.
        </p>
        <PdfRetry quoteId={quoteId} sinSesion />
      </div>
    );
  }
  return (
    <PdfView
      quoteId={quoteId}
      quote={state.quote}
      calculation={state.calculation}
      trace={state.trace}
      envioSeed={state.envioSeed}
      pdfDateIso={new Date().toISOString()}
      pieces={state.pieces}
      proyecto={state.proyecto}
      initialGenerated={state.generated}
      initialRevising={false}
      initialDiffData={null}
    />
  );
}
