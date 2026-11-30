/**
 * Crea (una vez por pestaña) la cookie de sesión que necesita el servidor, si hace falta.
 *
 * Sin esa cookie, el PDF y el encabezado del presupuesto se armaban sin sesión y mostraban
 * «Tu sesión no llegó al servidor». Si la cookie recién se creó, se refresca la página una vez
 * para que el servidor ya la vea.
 */
"use client";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { syncSessionCookie } from "@/lib/session-sync";

const FLAG = "ssr_cookie_synced_v1";

export function SessionSync() {
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (pathname === "/login") return;
    try {
      if (sessionStorage.getItem(FLAG)) return;
    } catch {
      return;
    }
    let cancelled = false;
    syncSessionCookie().then((ok) => {
      if (!ok || cancelled) return;
      try {
        sessionStorage.setItem(FLAG, "1");
      } catch {
        /* sin sessionStorage: se reintenta en la próxima carga */
      }
      router.refresh();
    });
    return () => {
      cancelled = true;
    };
  }, [pathname, router]);

  return null;
}
