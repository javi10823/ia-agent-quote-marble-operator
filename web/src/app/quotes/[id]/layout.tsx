/**
 * Layout del quote · chrome shell aplicado.
 *
 * Wraps las 5 rutas de pasos (`/quotes/[id]/{brief,contexto,
 * despiece,calculo,pdf}`) con sidebar + topbar + qhead + stepper.
 *
 * Sprint 2.5 fix-up #2: server component async que resuelve el quote
 * via `getQuoteMetadata(params.id)` (lookup contra DASHBOARD_QUOTES).
 * Antes usaba CANONICAL_QUOTE hardcodeado — provocaba que el Qhead
 * y Topbar siempre mostraran datos de PRES-018 sin importar la URL.
 */
import { Sidebar } from "@/components/chrome/Sidebar";
import { QuoteHeaderLive } from "@/components/chrome/QuoteHeaderLive";
import { Stepper } from "@/components/chrome/Stepper";
import { getQuoteMetadata } from "@/lib/api";
import { getServerToken } from "@/lib/auth-server";

export default async function QuoteLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: { id: string };
}) {
  // Sprint 4 ssr-auth (Opción D): JWT desde cookie httpOnly de vercel.app
  // (sincronizada en login via `/api/session`). Si no hay (pre-login /
  // cookie expirada / borrada), `bearerToken: null` → real.ts degrada
  // graceful al `ssrFallbackHeader` (mismo comportamiento previo).
  const bearerToken = getServerToken();
  const quote = await getQuoteMetadata(params.id, { bearerToken });

  return (
    <div className="page">
      <Sidebar />
      <main className="main">
        <QuoteHeaderLive initial={quote} />
        <Stepper status={quote.status} />
        <div className="body no-chat">{children}</div>
      </main>
    </div>
  );
}
