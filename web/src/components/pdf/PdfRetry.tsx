/**
 * Salidas de la pantalla de PDF cuando no se pudieron cargar los datos.
 *
 * Antes el error era un texto sin ningún botón: el operador quedaba sin forma de seguir.
 */
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { syncSessionCookie } from "@/lib/session-sync";

export function PdfRetry({ quoteId, sinSesion }: { quoteId: string; sinSesion: boolean }) {
  const router = useRouter();
  return (
    <div style={{ display: "flex", gap: 8, marginTop: 16, flexWrap: "wrap" }}>
      {sinSesion ? (
        <>
          <button
            type="button"
            className="btn primary"
            data-testid="pdf-error-resync"
            onClick={async () => {
              // Primero se intenta recrear la cookie de sesión con la sesión que ya tiene el navegador.
              await syncSessionCookie();
              router.refresh();
            }}
          >
            Reintentar
          </button>
          <Link href="/login?reason=expired" className="btn ghost" data-testid="pdf-error-login">
            Volver a iniciar sesión
          </Link>
        </>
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
