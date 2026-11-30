/**
 * Sincroniza el JWT del navegador a la cookie que leen las pantallas que se arman en el servidor
 * (PDF, encabezado del presupuesto). El login ya lo hace; esto lo repite cuando la cookie falta
 * (sesión iniciada de otra forma, o antes de que existiera la cookie), sin pedir volver a entrar.
 */
import { getSession } from "@/lib/auth";

export async function syncSessionCookie(): Promise<boolean> {
  const session = getSession();
  if (!session?.token) return false;
  try {
    const res = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: session.token }),
    });
    return res.ok;
  } catch {
    return false;
  }
}
