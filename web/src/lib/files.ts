/**
 * Archivos generados (PDF y Excel) servidos por la API.
 *
 * La dirección guardada es relativa (`/files/<id>/<nombre>.pdf`). Abrirla tal cual la resuelve contra
 * el sitio de la web, que no tiene tu sesión de la API → «No autenticado». Hay que abrirla contra la
 * API (donde sí viaja la cookie de sesión) y, antes, comprobar que el archivo exista: el disco del
 * servidor se borra en cada deploy y, si no hay respaldo en Drive, el archivo ya no está.
 */
const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");

/** Dirección completa del archivo, contra la API. */
export function absoluteFileUrl(path: string): string {
  if (!path) return "";
  if (/^https?:\/\//i.test(path)) return path;
  try {
    return new URL(path, API_URL || (typeof window !== "undefined" ? window.location.origin : "http://localhost")).toString();
  } catch {
    return `${API_URL}${path}`;
  }
}

/** ¿Hay un servidor al que consultar? (en modo de prueba no). */
export const FILES_NEED_CHECK = API_URL !== "";

export type FileCheck = "ok" | "missing" | "auth" | "error";

/** ¿Se puede abrir el archivo? No lo descarga: corta apenas llegan los encabezados. */
export async function checkFile(path: string): Promise<FileCheck> {
  const url = absoluteFileUrl(path);
  if (!url) return "missing";
  // Sin API real (modo de prueba) no hay servidor que consultar: se abre directo.
  if (!API_URL) return "ok";
  const ctrl = new AbortController();
  try {
    // redirect:"manual": un 302 a Drive (respaldo del servidor) cuenta como «existe».
    const r = await fetch(url, { credentials: "include", redirect: "manual", signal: ctrl.signal });
    if (r.type === "opaqueredirect" || r.ok) return "ok";
    if (r.status === 401 || r.status === 403) return "auth";
    if (r.status === 404) return "missing";
    return "error";
  } catch {
    return "error";
  } finally {
    ctrl.abort();
  }
}

export const FILE_MESSAGES: Record<Exclude<FileCheck, "ok"> | "nodrive", string> = {
  missing:
    "Este archivo ya no está en el servidor (se borra cuando se actualiza el sistema). Generalo de nuevo y vas a poder descargarlo.",
  nodrive:
    "Este PDF todavía no está en Drive, así que no hay un enlace para compartir. Generalo de nuevo y se sube solo.",
  auth: "Tu sesión venció. Volvé a iniciar sesión para descargar el archivo.",
  error: "No se pudo abrir el archivo ahora. Probá de nuevo en un momento.",
};
