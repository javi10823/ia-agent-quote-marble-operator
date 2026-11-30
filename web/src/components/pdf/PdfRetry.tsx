/**
 * Salidas de la pantalla de PDF cuando no se pudieron cargar los datos.
 *
 * Antes el error era un texto sin ningún botón: el operador quedaba sin forma de seguir.
 */
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

export function PdfRetry({ quoteId, sinSesion }: { quoteId: string; sinSesion: boolean }) {
  const router = useRouter();
  return (
    <div style={{ display: "flex", gap: 8, marginTop: 16, flexWrap: "wrap" }}>
      {sinSesion ? (
        <Link href="/login?reason=expired" className="btn primary" data-testid="pdf-error-login">
          Volver a iniciar sesión
        </Link>
      ) : (
        <button
          type="button"
          className="btn primary"
          data-testid="pdf-error-retry"
          onClick={() => router.refresh()}
        >
          Reintentar
        </button>
      )}
      <Link
        href={`/quotes/${encodeURIComponent(quoteId)}/calculo`}
        className="btn ghost"
        data-testid="pdf-error-back"
      >
        Volver al cálculo (paso 4)
      </Link>
    </div>
  );
}
