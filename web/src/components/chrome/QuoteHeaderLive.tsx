/**
 * Encabezado del presupuesto (Topbar + Qhead) que se completa en el navegador.
 *
 * El layout lo arma en el servidor, pero ahí no llega la sesión del operador (la cookie es del
 * navegador): el servidor devuelve el marcador "—" y el título quedaba como «Presupuesto 9aa1da65»
 * con el id interno en todas las pantallas. Si el servidor no trajo los datos, se piden de nuevo
 * desde el navegador, donde sí hay sesión.
 */
"use client";

import { useEffect, useState } from "react";
import { getQuoteMetadata, type QuoteHeader } from "@/lib/api";
import { AuditTray } from "@/components/observability/AuditTray";
import { Qhead } from "./Qhead";
import { QUOTE_CHANGED } from "@/lib/quoteEvents";
import { Stepper } from "./Stepper";
import { Topbar } from "./Topbar";

export function QuoteHeaderLive({ initial }: { initial: QuoteHeader }) {
  const [quote, setQuote] = useState<QuoteHeader>(initial);

  useEffect(() => {
    setQuote(initial);
    if (initial.client !== "—") return; // el servidor ya trajo los datos reales
    let cancelled = false;
    getQuoteMetadata(initial.id)
      .then((q) => {
        if (!cancelled) setQuote(q);
      })
      .catch(() => {
        /* se queda con el marcador: el encabezado muestra el id corto */
      });
    return () => {
      cancelled = true;
    };
  }, [initial]);

  // Cuando otra pantalla guarda un cambio (piezas, opciones) el estado puede haber cambiado
  // (p. ej. «Generado» vuelve a «Borrador»): se vuelve a leer.
  useEffect(() => {
    let cancelled = false;
    const reload = () => {
      getQuoteMetadata(initial.id)
        .then((q) => {
          if (!cancelled) setQuote(q);
        })
        .catch(() => {
          /* se queda con lo que tenía */
        });
    };
    window.addEventListener(QUOTE_CHANGED, reload);
    return () => {
      cancelled = true;
      window.removeEventListener(QUOTE_CHANGED, reload);
    };
  }, [initial.id]);

  return (
    <>
      <Topbar quote={quote} />
      {/* Sprint 3 observability · banner top global gateado por body[data-audit="on"]. */}
      <AuditTray quoteId={quote.id} />
      <Qhead quote={quote} />
      {/* La barra de pasos usa el mismo dato corregido en el navegador: el del servidor no tiene tu
          sesión y llega como «borrador», lo que dejaba el paso PDF pendiente en uno ya generado. */}
      <Stepper status={quote.status} />
    </>
  );
}
