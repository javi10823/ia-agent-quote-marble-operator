/**
 * Client real (HTTP) · Sprint 3 api-integration · B3 incremental.
 *
 * Wirea SOLO las 3 funciones que mapean limpio a endpoints REST del backend
 * Railway: streamChat, listQuotes, getQuoteMetadata. El resto (createDraftQuote
 * + 6 sin endpoint) se queda en mocks.ts (ver index.ts + docs/known-issues.md).
 *
 * Reglas críticas:
 * - `credentials: "include"` en TODOS los fetch (cookie httpOnly cross-origin
 *   railway.app ↔ vercel.app no viaja sin esto).
 * - `handleApiError(response)` ante 401 → clearSession + redirect /login.
 * - Adapters de shape: el backend devuelve schemas distintos a los mocks; el
 *   adapter preserva la signature/tipo que el frontend ya consume. Campos que
 *   el backend no expone se degradan a "—" (em dash), NO a 0/null.
 */
import { handleApiError } from "@/lib/auth";
import {
  ApiError,
  type ChatScope,
  type ChatStreamChunk,
  type ContextConfirmInput,
  ContextIncompleteError,
  type CreateDraftQuoteInput,
  type CreateDraftQuoteResponse,
  type DashboardQuote,
  type DashboardStatus,
  type ListQuotesFilters,
  type QuoteHeader,
} from "./types";

// Garantizado no-vacío por el gate USE_REAL_API de index.ts.
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

const DEFAULT_TIMEOUT_MS = 30_000;

/** fetch con credentials:include + timeout + 401 handling + merge de signal externo.
 *
 * Sprint 4 ssr-auth (Opción D): `bearerToken` opcional inyecta
 * `Authorization: Bearer <token>` cuando se pasa. SSR (`typeof window ===
 * "undefined"`) lo usa para autenticar con el JWT leído de la cookie
 * httpOnly vercel · client-side sigue dependiendo de la cookie cross-origin
 * de Railway via `credentials: "include"` (no necesita el header).
 */
async function apiFetch(
  path: string,
  init: RequestInit & { signal?: AbortSignal; bearerToken?: string | null } = {},
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<Response> {
  const ctrl = new AbortController();
  const timeout = setTimeout(() => ctrl.abort(), timeoutMs);
  if (init.signal) {
    if (init.signal.aborted) ctrl.abort();
    else init.signal.addEventListener("abort", () => ctrl.abort(), { once: true });
  }
  const { bearerToken, ...rest } = init;
  const headers = new Headers(rest.headers);
  if (bearerToken) headers.set("Authorization", `Bearer ${bearerToken}`);
  try {
    const response = await fetch(`${API_URL}${path}`, {
      ...rest,
      headers,
      credentials: "include",
      signal: ctrl.signal,
    });
    handleApiError(response); // 401 → clearSession + redirect /login?reason=expired
    return response;
  } finally {
    clearTimeout(timeout);
  }
}

/* ─── listQuotes ─────────────────────────────────────────────────────
   GET /api/quotes → array plano de QuoteListResponse.
   Adapter: client_name→client, total_*→amount/currency. Campos que el
   backend NO expone (m2, lastActivityDays, daysToExpire) → "—". */

interface RealQuoteListItem {
  id: string;
  client_name: string;
  project: string;
  material: string | null;
  total_ars: number | null;
  total_usd: number | null;
  status: string;
  created_at: string;
  updated_at?: string | null;
  source?: string | null;
  is_read?: boolean | null;
  /** Marca liviana del vigía: cantidad de avisos + primeros textos. null = todavía no se calculó. */
  vigia?: { n?: number; textos?: string[]; at?: string } | null;
}

/** Los estados reales del backend se muestran tal cual (antes "pending" y "validated" salían
 * como "Borrador"). Lo desconocido cae en borrador. */
function adaptStatus(s: string): DashboardStatus {
  return (
    ["draft", "pending", "validated", "sent", "expired", "lost"].includes(s) ? s : "draft"
  ) as DashboardStatus;
}

/** Días desde la última actividad (updated_at, o created_at si falta). */
function daysSince(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((Date.now() - t) / 86_400_000));
}

/** El backend no expone m2/actividad/vigencia → degradación a em dash. */
const EM_DASH = "—" as unknown as number; // el componente lo renderiza como string; ver known-issues

export function adaptListItem(item: RealQuoteListItem): DashboardQuote {
  const currency: "ARS" | "USD" = (item.total_usd ?? 0) > 0 ? "USD" : "ARS";
  const amount = currency === "USD" ? (item.total_usd ?? 0) : (item.total_ars ?? 0);
  return {
    id: item.id,
    // Quote.source del backend ("web" | "operator"). Si el backend no lo
    // manda, resolveQuoteSource cae al prefijo del id (`web-*`).
    source: item.source === "web" ? "web" : item.source === "operator" ? "operator" : undefined,
    isRead: item.is_read !== false,
    client: item.client_name || "Cliente sin identificar",
    clientFull: item.client_name || item.project || "—",
    material: item.material || "—",
    m2: EM_DASH, // backend no expone m² en el listado (Sprint 4: derive-fields)
    currency,
    amount,
    amountSecondary: null,
    status: adaptStatus(item.status),
    lastActivityDays: (daysSince(item.updated_at ?? item.created_at) ?? EM_DASH) as number,
    daysToExpire: EM_DASH, // sin policy de vigencia en backend
    sentDate: null,
    alertas: item.vigia && Number(item.vigia.n) > 0 ? Number(item.vigia.n) : undefined,
    alertasTexto: item.vigia && Number(item.vigia.n) > 0 ? item.vigia.textos?.[0] : undefined,
  } as unknown as DashboardQuote;
}

export async function listQuotes(
  filters?: ListQuotesFilters,
  options?: { signal?: AbortSignal },
): Promise<DashboardQuote[]> {
  const response = await apiFetch("/api/quotes?limit=200", { signal: options?.signal });
  if (!response.ok)
    throw new ApiError("LIST_QUOTES_FAILED", `GET /api/quotes ${response.status}`, response.status);
  const data = (await response.json()) as RealQuoteListItem[];
  let quotes = data.map(adaptListItem);
  // Filtros client-side (el backend solo pagina, no filtra por status/search).
  if (filters?.statuses && filters.statuses.length > 0) {
    quotes = quotes.filter((q) => filters.statuses!.includes(q.status));
  }
  if (filters?.search) {
    const needle = filters.search.toLowerCase();
    quotes = quotes.filter((q) => q.client.toLowerCase().includes(needle));
  }
  // kpi pre-filters dependen de m2/actividad que el real no expone → no se aplican
  // (la tabla muestra todo; los KPI cards quedan en mock · ver known-issues).
  return quotes;
}

/* ─── getQuoteMetadata ───────────────────────────────────────────────
   GET /api/quotes/{id} → QuoteDetailResponse. m² no está como campo: se
   intenta derivar de quote_breakdown.dual_read_result.sectores[].m2_total. */

interface RealQuoteDetail {
  id: string;
  client_name: string;
  project: string;
  material: string | null;
  status: string;
  quote_breakdown?: {
    /** m² del último cálculo (refleja ediciones del despiece). */
    material_m2?: number;
    dual_read_result?: {
      sectores?: Array<{ m2_total?: { valor?: number } }>;
    };
  } | null;
}

function deriveM2(detail: RealQuoteDetail): number {
  // El m² calculado manda: el del dual-read es el de la lectura original y
  // queda viejo si el operador editó piezas.
  const calc = detail.quote_breakdown?.material_m2;
  if (typeof calc === "number" && calc > 0) return Math.round(calc * 100) / 100;
  const sectores = detail.quote_breakdown?.dual_read_result?.sectores;
  if (Array.isArray(sectores) && sectores.length > 0) {
    const total = sectores.reduce((sum, s) => sum + (s.m2_total?.valor ?? 0), 0);
    if (total > 0) return Math.round(total * 100) / 100;
  }
  // No derivable → "—" degradado. Cast: el tipo es number pero toLocaleString
  // sobre un string devuelve el string ("— m²"). Ver known-issues + Sprint 4.
  return "—" as unknown as number;
}

/** Placeholder con em dash para SSR sin cookie (ver bloque de doc arriba). */
function ssrFallbackHeader(quoteId: string): QuoteHeader {
  return {
    id: quoteId,
    client: "—",
    clientFull: "—",
    material: "—",
    m2: "—" as unknown as number,
    status: "draft",
  };
}

/**
 * GET /api/quotes/{id} · resiliente para SSR.
 *
 * `/quotes/[id]/layout.tsx` es un async Server Component que hace
 * `await getQuoteMetadata`. En SSR (Node) el fetch NO lleva la cookie
 * httpOnly del browser (auth client-held · PR #463 Opción 1) → 401. Si
 * tiráramos, el Server Component crashea con "Application error" en el
 * 100% de las quotes reales (bug detectado por smoke CFC).
 *
 * Fix: en SSR (`typeof window === "undefined"`) devolvemos un header
 * placeholder ("—") en vez de throw — el chrome shell rendea, la
 * navegación funciona, y el contenido client-side (contexto/despiece)
 * trae sus datos. Client-side los errores SÍ se propagan (el chrome ya
 * está montado y el browser tiene cookie). Sprint 4 (sprint-4/ssr-auth)
 * trae la metadata real en SSR. Ver docs/known-issues.md.
 */
export async function getQuoteMetadata(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<QuoteHeader> {
  // Sprint 4 ssr-auth (Opción D): en SSR el browser no nos manda la cookie
  // httpOnly cross-origin de Railway. El Server Component caller (layout)
  // lee el JWT con `getServerToken()` de `@/lib/auth-server` y lo pasa por
  // `options.bearerToken`. NO importamos `auth-server` desde acá porque
  // este módulo se incluye en el bundle client y `next/headers` solo
  // existe en server (Next 14 build error).
  //
  // Si no hay token (pre-login / cookie expirada), bearerToken queda null
  // → request sale sin auth → backend 401 → catch degrada graceful con
  // `ssrFallbackHeader` (mismo comportamiento previo a este PR).
  try {
    const response = await apiFetch(`/api/quotes/${encodeURIComponent(quoteId)}`, {
      signal: options?.signal,
      bearerToken: options?.bearerToken ?? null,
    });
    if (response.status === 404) {
      throw new ApiError("QUOTE_NOT_FOUND", `Quote ${quoteId} no encontrado`, 404);
    }
    if (!response.ok) {
      throw new ApiError(
        "GET_QUOTE_FAILED",
        `GET /api/quotes/${quoteId} ${response.status}`,
        response.status,
      );
    }
    const detail = (await response.json()) as RealQuoteDetail;
    return {
      id: detail.id,
      client: detail.client_name || "Cliente sin identificar",
      clientFull: detail.client_name || detail.project || "—",
      material: detail.material || "—",
      m2: deriveM2(detail),
      status: adaptStatus(detail.status) as QuoteHeader["status"],
      clientName: (detail.client_name || "").trim(),
      project: (detail.project || "").trim(),
    };
  } catch (error) {
    // SSR sin cookie → degradación graceful (no crashea el Server Component).
    if (typeof window === "undefined") {
      return ssrFallbackHeader(quoteId);
    }
    // Client-side: error real, propagar (el chrome ya montado lo maneja).
    throw error;
  }
}

/* ─── streamChat ─────────────────────────────────────────────────────
   POST /api/quotes/{id}/chat · multipart/form-data (message + plan_files).
   Response text/event-stream `data: {json}\n\n` + `: keepalive\n\n` comments.
   Mantiene la signature del mock (ReadableStream<ChatStreamChunk>) para que
   useChatScoped y los 50 E2E no cambien. El `scope` no existe en el backend
   (rutea por contenido del message) → se ignora en el body. */

export function streamChat(
  quoteId: string,
  message: string,
  _scope: ChatScope,
  options?: {
    signal?: AbortSignal;
    targetPieceId?: string;
    planFiles?: File[];
    /** true = turno del flujo del presupuesto (botones «Confirmar»): el agente completo, con herramientas.
     *  Sin esto, el scope manda al chat de AYUDA del paso, que explica y no ejecuta. */
    flow?: boolean;
  },
): ReadableStream<ChatStreamChunk> {
  return new ReadableStream<ChatStreamChunk>({
    async start(controller) {
      try {
        const form = new FormData();
        // Chat enfocado en una pieza: el servidor necesita saber cuál (si no, responde como
        // si fuera el flujo entero).
        const focused = _scope === "despiece" && options?.targetPieceId;
        form.append(
          "message",
          focused ? `[PIEZA_CHAT:${options?.targetPieceId}] ${message}` : message,
        );
        for (const f of options?.planFiles ?? []) form.append("plan_files", f);
        if (!options?.flow) form.append("scope", _scope);

        const response = await apiFetch(
          `/api/quotes/${encodeURIComponent(quoteId)}/chat`,
          { method: "POST", body: form, signal: options?.signal },
          120_000, // SSE long-lived
        );
        if (!response.ok || !response.body) {
          controller.enqueue({
            type: "error",
            content:
              response.status === 429
                ? "Se llegó al tope de uso del mes. Avisale a Javi."
                : "Valentina no pudo responder ahora. Probá de nuevo en un momento.",
          });
          controller.enqueue({ type: "done", error: true });
          controller.close();
          return;
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          // SSE: eventos separados por blank line. Tolera `: keepalive` comments.
          const blocks = buffer.split("\n\n");
          buffer = blocks.pop() ?? "";
          for (const block of blocks) {
            const dataLine = block.split("\n").find((l) => l.startsWith("data: "));
            if (!dataLine) continue; // comment / keepalive → skip
            const json = dataLine.slice(6);
            try {
              const chunk = JSON.parse(json) as ChatStreamChunk;
              controller.enqueue(chunk);
              if (chunk.type === "done") {
                controller.close();
                return;
              }
            } catch {
              console.warn("[streamChat] SSE parse failed:", json.slice(0, 120));
            }
          }
        }
        controller.enqueue({ type: "done" });
        controller.close();
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          controller.close();
          return;
        }
        controller.enqueue({ type: "error", content: "Error de conexión con el chat" });
        controller.enqueue({ type: "done", error: true });
        controller.close();
      }
    },
  });
}

/* ─── createDraftQuote · Sprint 4 paso-1-real ──────────────────────────
   Wire real del paso 1 brief upload. Secuencia 2-calls al backend Railway:

     1) POST /api/quotes (JSON)              → crea Quote shell con UUID + status=draft
     2) POST /api/quotes/{id}/chat (multipart) → multipart con message=briefText +
        plan_files=[planFile, ...photos]. Backend SSE-streamea progreso del
        agente. Drainemos el stream completo INTERNAMENTE (no exponemos al
        frontend en este sub-PR · UX = BriefProcessing skeleton existente · sub-PR
        siguiente `paso-1-sse-stream` agrega progress real al usuario).

   Mantiene la signature contractual del mock:
   `createDraftQuote(input, options) → {id, status:"draft", createdAt}`.
   El hook `useBriefUpload` no necesita cambios. */

interface RealCreateQuoteResponse {
  id: string;
}

async function createEmptyQuote(
  signal: AbortSignal | undefined,
  bearerToken: string | null | undefined,
): Promise<string> {
  const createResponse = await apiFetch(
    "/api/quotes",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({}),
      signal,
      bearerToken,
    },
    10_000,
  ).catch((err) => {
    // Corte por tiempo sin que el operador cancele: tiene que verse como error, no como cancelación.
    if (err instanceof DOMException && err.name === "AbortError" && !signal?.aborted) {
      throw new ApiError("CREATE_QUOTE_FAILED", "El servidor tardó demasiado. Reintentá.", 504);
    }
    throw err;
  });
  if (!createResponse.ok) {
    throw new ApiError(
      "CREATE_QUOTE_FAILED",
      `POST /api/quotes falló (${createResponse.status}). Reintentá en unos segundos.`,
      createResponse.status,
    );
  }
  const { id } = (await createResponse.json()) as RealCreateQuoteResponse;
  if (!id) {
    throw new ApiError("CREATE_QUOTE_MALFORMED", "Backend no devolvió quote id.", 502);
  }
  return id;
}

export async function createDraftQuote(
  input: CreateDraftQuoteInput,
  options?: {
    signal?: AbortSignal;
    bearerToken?: string | null;
    /** Recibe cada aviso `action` del agente ("📐 Leyendo medidas…") para mostrarlo en vivo. */
    onProgress?: (text: string) => void;
    /** Presupuesto de un intento anterior sin confirmar: se reusa en vez de crear otro. */
    existingQuoteId?: string;
    /** Avisa el id apenas existe, para no perderlo si después falla algo. */
    onCreated?: (id: string) => void;
  },
): Promise<CreateDraftQuoteResponse> {
  const { signal, bearerToken, onProgress, existingQuoteId, onCreated } = options ?? {};

  // ── Paso 1) POST /api/quotes → quote_id
  // Body opcional `{status}` se omite · backend default = "draft".
  // Timeout corto (10s) · el endpoint solo crea un UUID en DB · si esto falla
  // ya hay un problema serio (DB down, auth invalida, etc.).
  const id = existingQuoteId ?? (await createEmptyQuote(signal, bearerToken));
  onCreated?.(id);

  // ── Paso 2) POST /api/quotes/{id}/chat → SSE drained
  // Multipart con message=briefText + plan_files. El backend acepta
  // `plan_files=[]` (router.py:2089 default `File([])`), así que el field
  // se omite cuando `planFile` viene null (ruta "Cargar a mano →" o
  // text-only del mockup paso 1).
  const form = new FormData();
  // Sprint 4 paso-1-chips-brief-libre: prefix LITERAL con chips opcionales
  // del paso 1 A/B cuando vienen poblados · el agente parsea el message
  // completo y extrae al contexto del paso 2.
  const chipParts: string[] = [];
  if (input.cliente?.trim()) chipParts.push(`Cliente: ${input.cliente.trim()}`);
  if (input.ambiente?.trim()) chipParts.push(`Ambiente: ${input.ambiente.trim()}`);
  if (input.plazo?.trim()) chipParts.push(`Plazo: ${input.plazo.trim()}`);
  const chipsPrefix = chipParts.length ? `${chipParts.join(" · ")}\n\n` : "";
  // Backend requiere `message` no-vacío como Form(...). Si el operador NO
  // tipeó nada, pasamos un texto mínimo descriptivo · el agente igual usa los
  // archivos/chips para inferir contexto.
  const briefBody = input.briefText?.trim() || "Procesá este brief y armá presupuesto.";
  form.append("message", `${chipsPrefix}${briefBody}`);
  // planFile opcional · skip si null (ruta carga manual / text-only).
  if (input.planFile) {
    form.append("plan_files", input.planFile);
  }
  for (const photo of input.photos ?? []) {
    form.append("plan_files", photo);
  }

  // Sin un `done` del servidor no se sabe si terminó de procesar (y un corte de
  // conexión puede frenarlo a la mitad): nunca se asume éxito.
  const unconfirmed = () =>
    signal?.aborted
      ? new DOMException("Cancelado", "AbortError")
      : new ApiError(
          "BRIEF_UNCONFIRMED",
          "Se cortó la conexión antes de que Valentina terminara. El presupuesto quedó creado: abrilo y revisá qué falta, o reintentá (usa el mismo, no crea otro).",
          502,
        );

  // SSE long-lived · el procesamiento agéntico (Sonnet + tools + posible
  // dual-read Opus) puede tomar 30-90s. Timeout 180s con headroom.
  let chatResponse: Response;
  try {
    chatResponse = await apiFetch(
      `/api/quotes/${encodeURIComponent(id)}/chat`,
      { method: "POST", body: form, signal, bearerToken },
      180_000,
    );
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw unconfirmed();
  }
  if (!chatResponse.ok || !chatResponse.body) {
    throw new ApiError(
      "BRIEF_PROCESS_FAILED",
      `POST /api/quotes/{id}/chat falló (${chatResponse.status}). Reintentá.`,
      chatResponse.status,
    );
  }

  // Drain del stream · cazamos chunks `error` y `done.error=true` para
  // surface el problema al hook como ApiError. Los demás chunks (text, action,
  // context_analysis, dual_read_result) se descartan · el contexto poblado lo
  // lee el page server-side del paso 2 directo del backend.
  const reader = chatResponse.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let streamError: string | null = null;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const dataLine = block.split("\n").find((l) => l.startsWith("data: "));
        if (!dataLine) continue;
        const json = dataLine.slice(6);
        try {
          const chunk = JSON.parse(json) as ChatStreamChunk;
          if (chunk.type === "error") {
            streamError = chunk.content ?? chunk.message ?? "El agente reportó un error.";
          }
          if (chunk.type === "action" && chunk.content) {
            onProgress?.(chunk.content);
          }
          if (chunk.type === "done") {
            if (chunk.error || streamError) {
              throw new ApiError(
                "BRIEF_AGENT_ERROR",
                streamError ?? "El agente no pudo procesar el brief.",
                502,
              );
            }
            // Única salida exitosa: el servidor avisó que terminó.
            return {
              id,
              status: "draft",
              createdAt: new Date().toISOString(),
            };
          }
        } catch (parseErr) {
          if (parseErr instanceof ApiError) throw parseErr;
          // Línea SSE malformada · skip en silencio (consistente con streamChat).
          console.warn("[createDraftQuote] SSE parse failed:", json.slice(0, 120));
        }
      }
    }
  } catch (readErr) {
    if (readErr instanceof ApiError) throw readErr;
    throw unconfirmed();
  } finally {
    reader.releaseLock();
  }

  if (streamError) {
    throw new ApiError("BRIEF_AGENT_ERROR", streamError, 502);
  }
  throw unconfirmed();
}

/* ─── getAuditLog · Sprint 4 audit-trail-copy ─────────────────────────
   GET /api/quotes/{id}/audit-log → AuditLogResponse.

   Bearer SSR via apiFetch · timeout largo (60s) porque puede agregar
   miles de eventos. `full=true` quita la truncation (default 200 events).
*/

import type { AuditLogResponse } from "./types";

export async function getAuditLog(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null; full?: boolean },
): Promise<AuditLogResponse> {
  const { signal, bearerToken, full } = options ?? {};
  const qs = full ? "?full=true" : "";
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/audit-log${qs}`,
    { signal, bearerToken },
    60_000,
  );
  if (response.status === 404) {
    throw new ApiError("AUDIT_LOG_NOT_FOUND", `Quote ${quoteId} no encontrado`, 404);
  }
  if (!response.ok) {
    throw new ApiError(
      "AUDIT_LOG_FAILED",
      `GET /api/quotes/{id}/audit-log falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as AuditLogResponse;
}

/* ─── getContextForQuote · Sprint 4 paso-2-context-wire-real (Bug 1 fix) ──
   GET /api/quotes/{id} → QuoteDetailResponse · adapter sobre el breakdown.

   El backend devuelve `quote_breakdown` como JSON-libre dentro del response.
   El adapter `breakdownToContext()` (pure function) traduce el shape backend
   (`context_analysis_pending` / `verified_context_analysis` / `_brief_analysis_raw`)
   al shape `ContextResponse` que el UI del paso 2 ya consume.

   Manejo de errores:
   - 404 → ApiError CONTEXT_QUOTE_NOT_FOUND
   - 5xx → ApiError CONTEXT_LOAD_FAILED
   - response sin breakdown → adapter devuelve fields FALTA (preserva
     current "—" behavior · no crashea)
*/

import { breakdownToContext, type QuoteBreakdownLike } from "./adapters/context-from-breakdown";
import type { ContextResponse } from "./types";

interface RealQuoteDetailResponse {
  id: string;
  quote_breakdown?: QuoteBreakdownLike | null;
  project?: string | null;
  [key: string]: unknown;
}

export async function getContextForQuote(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<ContextResponse> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}`,
    { signal, bearerToken },
    30_000,
  );
  if (response.status === 404) {
    throw new ApiError("CONTEXT_QUOTE_NOT_FOUND", `Quote ${quoteId} no encontrado`, 404);
  }
  if (!response.ok) {
    throw new ApiError(
      "CONTEXT_LOAD_FAILED",
      `GET /api/quotes/{id} falló (${response.status})`,
      response.status,
    );
  }
  const detail = (await response.json()) as RealQuoteDetailResponse;
  // Adapter tolera breakdown null/undefined → devuelve todos los fields
  // como FALTA (preserva el current "—" behavior del UI).
  const ctx = breakdownToContext(detail.quote_breakdown ?? null, detail.project ?? null);
  return fillMissingFromQuote(ctx, detail);
}

/** Lo que el operador guardó (cliente, localidad, plazo, anafe) manda sobre el análisis del brief:
 * se edita en el presupuesto, y el análisis queda con lo que dijo el brief. Si el presupuesto no
 * guarda el análisis, esos campos se completan igual con lo que el presupuesto tiene. */
function fillMissingFromQuote(
  ctx: ContextResponse,
  detail: RealQuoteDetailResponse,
): ContextResponse {
  const filled: ContextResponse = { ...ctx };
  const text = (v: unknown) => (typeof v === "string" && v.trim() ? v.trim() : null);
  const bd = (detail.quote_breakdown ?? {}) as Record<string, unknown>;
  for (const [key, saved] of [
    ["cliente", text(detail.client_name)],
    ["localidad", text(detail.localidad)],
    ["plazo", text(bd.delivery_days)],
    ["material", text(detail.material)],
  ] as const) {
    if (!saved) continue;
    // Material solo completa lo que falta: el análisis lo trae más completo.
    if (key === "material" && ctx[key].origin !== "FALTA") continue;
    if (ctx[key].value !== saved) {
      filled[key] = {
        value: saved,
        origin: ctx[key].origin === "FALTA" ? "BRIEF" : ctx[key].origin,
      };
    }
  }
  if ((bd.anafe === true || detail.anafe === true) && !ctx.anafe.value) {
    filled.anafe = { value: true, origin: "BRIEF" };
  }
  // Pedidos del chatbot: sin análisis todavía, los datos están en las columnas y en lo que mandó el bot.
  if (ctx.contacto.origin === "FALTA") {
    const parts = [
      text(detail.client_phone) ? `Tel: ${text(detail.client_phone)}` : null,
      text(detail.client_email) ? `Email: ${text(detail.client_email)}` : null,
    ].filter(Boolean);
    if (parts.length > 0) filled.contacto = { value: parts.join(" · "), origin: "BRIEF" };
  }
  const webInput = (detail.web_input ?? {}) as Record<string, unknown>;
  if (ctx.plazo.origin === "FALTA" && text(webInput.plazo)) {
    filled.plazo = { value: text(webInput.plazo), origin: "BRIEF" };
  }
  return filled;
}

/* ─── getCatalogConfig / updateCatalogConfig · sub-PR 22.2.a ──────────
   GET /api/catalog/config → CatalogConfig blob.
   PUT /api/catalog/config { content } → { ok, catalog }.

   Endpoint backend ya existe (catalog/router.py · ALLOWED). PUT dispara
   3 invalidaciones de cache module-level en el worker actual · caveat
   multi-worker: otros workers tardan unos segundos. */

import {
  ConfigCamposError,
  type CatalogConfig,
  type ConfigCampos,
  type ConfigValor,
  type IaMetricas,
  type VigiaCalibracion,
} from "./types";

export async function getCatalogConfig(options?: {
  signal?: AbortSignal;
  bearerToken?: string | null;
}): Promise<CatalogConfig> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(`/api/catalog/config`, { signal, bearerToken }, 15_000);
  if (!response.ok) {
    throw new ApiError(
      "CONFIG_LOAD_FAILED",
      `GET /api/catalog/config falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as CatalogConfig;
}

export async function updateCatalogConfig(
  content: CatalogConfig,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<{ ok: boolean; catalog: string }> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    `/api/catalog/config`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
      signal,
      bearerToken,
    },
    20_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "CONFIG_SAVE_FAILED",
      `PUT /api/catalog/config falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as { ok: boolean; catalog: string };
}

/* ─── Catálogo · viewer + Dux importer + backups (sub-PR 22.2.b) ──────
   Wire directo contra los 8 endpoints de catalog/router.py. Mismo patrón
   que getCatalogConfig: apiFetch + bearerToken opcional (SSR) + ApiError
   con code semántico. Los multipart (import) NO setean Content-Type (el
   browser lo arma con el boundary). */

import type {
  CatalogBackup,
  CatalogContent,
  CatalogMeta,
  ImportApplyResponse,
  ImportPreview,
  RestoreBackupResponse,
} from "./types";

type AuthOpts = { signal?: AbortSignal; bearerToken?: string | null };

export async function listCatalogs(options?: AuthOpts): Promise<CatalogMeta[]> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(`/api/catalog/`, { signal, bearerToken }, 15_000);
  if (!response.ok) {
    throw new ApiError(
      "CATALOG_LIST_FAILED",
      `GET /api/catalog/ falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as CatalogMeta[];
}

export async function getCatalog(name: string, options?: AuthOpts): Promise<CatalogContent> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    `/api/catalog/${encodeURIComponent(name)}`,
    { signal, bearerToken },
    15_000,
  );
  if (!response.ok) {
    throw new ApiError(
      response.status === 404 ? "CATALOG_NOT_FOUND" : "CATALOG_LOAD_FAILED",
      `GET /api/catalog/${name} falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as CatalogContent;
}

export async function listBackups(name: string, options?: AuthOpts): Promise<CatalogBackup[]> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    `/api/catalog/backups/${encodeURIComponent(name)}`,
    { signal, bearerToken },
    15_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "BACKUPS_LIST_FAILED",
      `GET /api/catalog/backups/${name} falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as CatalogBackup[];
}

export async function restoreBackup(
  backupId: number,
  options?: AuthOpts,
): Promise<RestoreBackupResponse> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    `/api/catalog/backups/${backupId}/restore`,
    { method: "POST", signal, bearerToken },
    20_000,
  );
  if (!response.ok) {
    throw new ApiError(
      response.status === 404 ? "BACKUP_NOT_FOUND" : "RESTORE_FAILED",
      `POST /api/catalog/backups/${backupId}/restore falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as RestoreBackupResponse;
}

/** Lee `detail` del error 400 del backend (mensajes user-friendly de
    encoding/formato) y lo propaga como mensaje del ApiError. */
async function _errorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    return body.detail || fallback;
  } catch {
    return fallback;
  }
}

export async function importPreview(file: File, options?: AuthOpts): Promise<ImportPreview> {
  const { signal, bearerToken } = options ?? {};
  const form = new FormData();
  form.append("file", file);
  // Parser sincrónico sin timeout backend → damos 60s holgados (caveat PR).
  const response = await apiFetch(
    `/api/catalog/import-preview`,
    { method: "POST", body: form, signal, bearerToken },
    60_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "IMPORT_PREVIEW_FAILED",
      await _errorDetail(response, `import-preview falló (${response.status})`),
      response.status,
    );
  }
  return (await response.json()) as ImportPreview;
}

export async function importApply(
  input: {
    file: File;
    catalogs: string[];
    includeNew: boolean;
    sourceFile: string;
  },
  options?: AuthOpts,
): Promise<ImportApplyResponse> {
  const { signal, bearerToken } = options ?? {};
  const form = new FormData();
  form.append("file", input.file);
  form.append("catalogs", JSON.stringify(input.catalogs));
  form.append("include_new", String(input.includeNew));
  form.append("source_file", input.sourceFile);
  const response = await apiFetch(
    `/api/catalog/import-apply`,
    { method: "POST", body: form, signal, bearerToken },
    60_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "IMPORT_APPLY_FAILED",
      await _errorDetail(response, `import-apply falló (${response.status})`),
      response.status,
    );
  }
  return (await response.json()) as ImportApplyResponse;
}

/* ─── PDF real wire · sub-PR paso-5-pdf-real-wire ─────────────────────
   POST /api/quotes/{id}/generate    → PdfGeneratedInfo (gen v1)
   POST /api/quotes/{id}/regenerate  → PdfGeneratedInfo (gen v2 / refresh)
   GET  /api/quotes/{id}             → PdfGeneratedInfo | null (SSR estado C)
   getPdfV2DiffData queda en MOCK · no hay endpoint backend equivalente
   (mockup 21 paso-5-d-revision-v2 · sub-PR posterior abre el endpoint).

   Adapter de shape: backend devuelve `{ok, pdf_url, excel_url, drive_url}`
   snake_case + sin metadatos UI (pdfSizeKb, generatedBy, traceId, etc).
   El adapter mapea camelCase y degrada lo faltante a "—" o defaults
   conservadores (timestamp current). El UI ya muestra "—" cuando los
   placeholders aparecen (pattern de getQuoteMetadata real).

   Error mapping: el backend solo expone status code + detail string. El
   handler `_mapPdfError` traduce a codes UI-friendly (PDF_TIMEOUT,
   DRIVE_QUOTA, BREAKDOWN_MISSING, GENERIC) para que el modal renderee
   mensajes en español específicos.
*/

import type { PdfGeneratedInfo } from "./types";

interface RealGenerateResponse {
  ok?: boolean;
  pdf_url?: string | null;
  excel_url?: string | null;
  drive_url?: string | null;
  drive_pdf_url?: string | null;
  drive_excel_url?: string | null;
  drive_file_id?: string | null;
  error?: string | null;
  detail?: string | null;
}

interface RealQuoteWithDocs {
  id: string;
  pdf_url?: string | null;
  excel_url?: string | null;
  drive_url?: string | null;
  drive_pdf_url?: string | null;
  drive_excel_url?: string | null;
  drive_file_id?: string | null;
  updated_at?: string | null;
  client_name?: string | null;
  [key: string]: unknown;
}

// EM_DASH legacy del adapter de listQuotes (línea 91) es `as number` para
// degradar m². Acá usamos string puro · campos faltantes del backend se
// renderean como "—" en el UI sin cast.
const EM_DASH_STR = "—";

function _displayTimestamp(iso: string): string {
  try {
    const d = new Date(iso);
    const dd = String(d.getDate()).padStart(2, "0");
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const yyyy = d.getFullYear();
    const hh = String(d.getHours()).padStart(2, "0");
    const min = String(d.getMinutes()).padStart(2, "0");
    return `${dd}.${mm}.${yyyy} ${hh}:${min}`;
  } catch {
    return EM_DASH_STR;
  }
}

function _adaptToPdfInfo(
  raw: RealGenerateResponse | RealQuoteWithDocs,
  fallbackIso?: string,
): PdfGeneratedInfo | null {
  const pdfUrl = raw.pdf_url ?? "";
  if (!pdfUrl) return null;
  const generatedAtIso =
    ("updated_at" in raw && typeof raw.updated_at === "string" ? raw.updated_at : fallbackIso) ??
    new Date().toISOString();
  return {
    pdfUrl,
    excelUrl: raw.excel_url ?? "",
    driveUrl: raw.drive_url ?? "",
    drivePdfUrl: raw.drive_pdf_url ?? "",
    driveFolderPath: EM_DASH_STR,
    pdfSizeKb: 0,
    excelSizeKb: 0,
    generatedAtIso,
    generatedAtDisplay: _displayTimestamp(generatedAtIso),
    generatedBy: EM_DASH_STR,
    traceId: EM_DASH_STR,
    driveId: raw.drive_file_id ?? EM_DASH_STR,
  };
}

async function _readErrorBody(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === "string") return data.detail;
    // El backend corta la emisión con 422 y una LISTA de motivos (errores comerciales críticos): se muestran todos.
    if (Array.isArray(data?.detail)) {
      const motivos = data.detail.filter(
        (x: unknown): x is string => typeof x === "string" && x.trim() !== "",
      );
      if (motivos.length > 0) return motivos.join(" · ");
    }
    if (typeof data?.error === "string") return data.error;
  } catch {
    /* response no es JSON · cae al statusText */
  }
  return response.statusText || `HTTP ${response.status}`;
}

/** Mapea el status + detail del backend a un code UI-friendly. El modal
 * `PdfConfirmModal` consume el `code` para mostrar mensaje en español
 * específico (PDF_TIMEOUT → "está tardando...", BREAKDOWN_MISSING →
 * "falta procesar el contexto", etc). */
function _mapPdfError(status: number, detail: string): { code: string; message: string } {
  const lower = detail.toLowerCase();
  if (status === 504 || lower.includes("timeout")) {
    return { code: "PDF_TIMEOUT", message: detail };
  }
  if (
    lower.includes("drive") &&
    (lower.includes("quota") || lower.includes("límite") || lower.includes("limite"))
  ) {
    return { code: "DRIVE_QUOTA", message: detail };
  }
  if (
    status === 400 &&
    (lower.includes("quote_breakdown") ||
      lower.includes("datos de cálculo") ||
      lower.includes("datos de calculo"))
  ) {
    return { code: "BREAKDOWN_MISSING", message: detail };
  }
  if (status === 404) {
    return { code: "QUOTE_NOT_FOUND", message: detail };
  }
  return { code: "PDF_GENERIC", message: detail };
}

async function _doGenerateRequest(
  path: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<PdfGeneratedInfo> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    path,
    { method: "POST", signal, bearerToken },
    90_000, // PDF + Drive upload puede tardar
  );
  if (!response.ok) {
    const detail = await _readErrorBody(response);
    const { code, message } = _mapPdfError(response.status, detail);
    throw new ApiError(code, message, response.status);
  }
  const data = (await response.json()) as RealGenerateResponse;
  if (!data.ok) {
    const { code, message } = _mapPdfError(500, data.error ?? "Error desconocido");
    throw new ApiError(code, message, 500);
  }
  const adapted = _adaptToPdfInfo(data);
  if (!adapted) {
    throw new ApiError("PDF_NO_URL", "El backend respondió ok pero sin pdf_url", 500);
  }
  return adapted;
}

export async function triggerPdfGeneration(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<PdfGeneratedInfo> {
  return _doGenerateRequest(`/api/quotes/${encodeURIComponent(quoteId)}/generate`, options);
}

export async function triggerPdfV2Generation(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<PdfGeneratedInfo> {
  // /regenerate refresca PDF sin recalcular · semánticamente v2 (cambios
  // editoriales del operador sin tocar números del calculator).
  return _doGenerateRequest(`/api/quotes/${encodeURIComponent(quoteId)}/regenerate`, options);
}

export async function getPdfGeneratedInfo(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<PdfGeneratedInfo | null> {
  const { signal, bearerToken } = options ?? {};
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}`,
    { signal, bearerToken },
    20_000,
  );
  if (response.status === 404) return null;
  if (!response.ok) {
    throw new ApiError(
      "PDF_INFO_LOAD_FAILED",
      `GET /api/quotes/{id} falló (${response.status})`,
      response.status,
    );
  }
  const quote = (await response.json()) as RealQuoteWithDocs;
  return _adaptToPdfInfo(quote);
}

/* ─── listPiecesForQuote · Sprint 4 despiece-real-wire ───────────────────
   GET /api/quotes/{id}/pieces · backend serializa desde
   `quote_breakdown.dual_read_result.sectores[].tramos[]`. */

import type { Piece, PieceList } from "./types";

export async function listPiecesForQuote(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<PieceList> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(quoteId)}/pieces`, {
    signal: options?.signal,
    bearerToken: options?.bearerToken ?? null,
  });
  if (!response.ok) {
    throw new ApiError(
      "LIST_PIECES_FAILED",
      `GET /api/quotes/{id}/pieces ${response.status}`,
      response.status,
    );
  }
  const data = await response.json();
  return { ...data, alertas: data.alertas ?? [] } as PieceList;
}

/* ─── despiece mutations ─────────────────────────────────────────────────
   Editar, agregar y eliminar piezas va por endpoints REST que aplican el cambio por código
   (PATCH/POST/DELETE /api/quotes/{id}/pieces). Antes cada cambio armaba una frase para el chat
   y un modelo la interpretaba (~3 s y podía entender mal). `regenerateDespiece` sigue siendo
   mock-only (no tiene equivalente directo). */

async function _piecesRequest(
  quoteId: string,
  path: string,
  method: "PATCH" | "POST" | "DELETE",
  body: unknown,
  signal?: AbortSignal,
): Promise<PieceList> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/pieces${path}`,
    {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal,
    },
    30_000,
  );
  if (!response.ok) {
    let detail = "No se pudo guardar el cambio de la pieza.";
    try {
      const err = await response.json();
      if (typeof err?.detail === "string") detail = err.detail;
      else if (Array.isArray(err?.detail) && err.detail[0]?.msg) detail = String(err.detail[0].msg);
    } catch {
      /* respuesta sin cuerpo */
    }
    const friendly: Record<string, string> = {
      pieza_no_encontrada: "Esa pieza ya no existe en el despiece.",
      medida_invalida: "La medida tiene que ser mayor que cero.",
      cantidad_invalida: "La cantidad tiene que ser al menos 1.",
      tipo_no_editable: "No se puede cambiar el tipo de esta pieza: eliminala y agregá otra.",
      despiece_pendiente: "El despiece todavía no está listo.",
    };
    throw new ApiError("PIECE_SAVE_FAILED", friendly[detail] ?? detail, response.status);
  }
  const data = await response.json();
  return {
    pieces: data.pieces ?? [],
    status: data.status ?? "done",
    timeline: data.timeline ?? [],
    warnings: data.warnings ?? [],
    alertas: data.alertas ?? [],
    summary: data.summary ?? null,
  } as PieceList;
}

/** Responde preguntas pendientes del despiece: se aplican por código (sin modelo ni releer el plano). */
export async function answerPendingQuestions(
  quoteId: string,
  answers: Array<{ id: string; value: string; label?: string; detail?: string }>,
  options?: { signal?: AbortSignal; note?: string },
): Promise<PieceList> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/pending-answers`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers, ...(options?.note ? { note: options.note } : {}) }),
      signal: options?.signal,
    },
    30_000,
  );
  if (!response.ok) {
    let detail = "";
    try {
      const err = await response.json();
      if (typeof err?.detail === "string") detail = err.detail;
    } catch {
      /* respuesta sin cuerpo */
    }
    const friendly: Record<string, string> = {
      pregunta_no_encontrada: "Esa pregunta ya no está pendiente: recargá el despiece.",
      respuesta_invalida: "Esa respuesta no es una de las opciones.",
      patas_sin_piezas:
        "No se pudieron armar las patas: revisá las medidas de la isla o agregalas a mano.",
      despiece_pendiente: "El despiece todavía no está listo.",
    };
    throw new ApiError(
      "PENDING_ANSWER_FAILED",
      friendly[detail] ?? "No se pudo guardar la respuesta.",
      response.status,
    );
  }
  const data = await response.json();
  return {
    pieces: data.pieces ?? [],
    status: data.status ?? "done",
    timeline: data.timeline ?? [],
    warnings: data.warnings ?? [],
    alertas: data.alertas ?? [],
    summary: data.summary ?? null,
  } as PieceList;
}

/** Edita una pieza por código (sin modelo): nombre, medidas, cantidad o tipo. */
export async function updatePieceForQuote(
  quoteId: string,
  pieceId: string,
  partial: Partial<Piece>,
  options?: { signal?: AbortSignal },
): Promise<Piece> {
  const body: Record<string, unknown> = {};
  for (const k of ["label", "width_mm", "depth_mm", "quantity", "type"] as const) {
    if (k in partial && partial[k] !== undefined) body[k] = partial[k];
  }
  const after = await _piecesRequest(
    quoteId,
    `/${encodeURIComponent(pieceId)}`,
    "PATCH",
    body,
    options?.signal,
  );
  const found = after.pieces.find((p) => p.id === pieceId);
  if (!found)
    throw new ApiError("PIECE_NOT_FOUND", `Pieza ${pieceId} no existe en ${quoteId}`, 404);
  return found;
}

/** Agrega una pieza por código (sin modelo). */
export async function addPieceForQuote(
  quoteId: string,
  piece: Omit<Piece, "id" | "origin" | "confidence" | "extracted_from">,
  options?: { signal?: AbortSignal },
): Promise<Piece> {
  const before = await listPiecesForQuote(quoteId);
  const beforeIds = new Set(before.pieces.map((p) => p.id));
  const after = await _piecesRequest(
    quoteId,
    "",
    "POST",
    {
      type: piece.type || "encimera",
      label: piece.label,
      width_mm: piece.width_mm,
      depth_mm: piece.depth_mm,
      quantity: piece.quantity || 1,
      ambiente: piece.ambiente ?? undefined,
    },
    options?.signal,
  );
  const created = after.pieces.find((p) => !beforeIds.has(p.id));
  if (!created) throw new ApiError("PIECE_SAVE_FAILED", "No se pudo agregar la pieza.", 500);
  return created;
}

/** Elimina una pieza por código (sin modelo). */
export async function deletePieceForQuote(
  quoteId: string,
  pieceId: string,
  options?: { signal?: AbortSignal },
): Promise<void> {
  await _piecesRequest(quoteId, `/${encodeURIComponent(pieceId)}`, "DELETE", null, options?.signal);
}

/* ─── derive material · Sprint 4 derive-material-ui-wire ────────────────
   Carga los 9 catálogos materiales en paralelo + POST al endpoint backend
   `/api/quotes/{id}/derive-material` (router.py:1363 · ya cableado).
   `calculate_quote._find_material()` hace fuzzy lookup por `name`
   (case-insensitive + normalize) · el dropdown envía `item.name`. */

export interface MaterialOption {
  brand: string;
  name: string;
  sku: string;
  thickness_mm?: number;
}

export interface DeriveMaterialResponse {
  ok: true;
  quote_id: string;
  material: string;
  total_ars: number | null;
  total_usd: number | null;
  derived_from: string;
}

const _MATERIAL_CATALOGS = [
  "materials-silestone",
  "materials-purastone",
  "materials-dekton",
  "materials-neolith",
  "materials-puraprima",
  "materials-laminatto",
  "materials-granito-nacional",
  "materials-granito-importado",
  "materials-marmol",
];

export async function getMaterialsList(options?: {
  signal?: AbortSignal;
}): Promise<MaterialOption[]> {
  const results = await Promise.all(
    _MATERIAL_CATALOGS.map(async (name) => {
      try {
        const response = await apiFetch(`/api/catalog/${encodeURIComponent(name)}`, {
          signal: options?.signal,
        });
        if (!response.ok) return { name, items: [] as unknown[] };
        const data = (await response.json()) as { items?: unknown[] } | unknown[];
        // Backend devuelve `{items: [...]}` o array directo según catalog · normalizar.
        const items = Array.isArray(data)
          ? data
          : Array.isArray((data as { items?: unknown[] }).items)
            ? (data as { items: unknown[] }).items
            : [];
        return { name, items };
      } catch {
        return { name, items: [] as unknown[] };
      }
    }),
  );
  const out: MaterialOption[] = [];
  for (const { name: catalogName, items } of results) {
    const brand = catalogName.replace("materials-", "").replace(/-/g, " ");
    for (const raw of items) {
      const it = raw as { name?: string; sku?: string; thickness_mm?: number };
      if (typeof it.name !== "string" || !it.name.trim()) continue;
      out.push({
        brand,
        name: it.name,
        sku: typeof it.sku === "string" ? it.sku : "",
        thickness_mm: typeof it.thickness_mm === "number" ? it.thickness_mm : undefined,
      });
    }
  }
  return out;
}

export async function deriveMaterialForQuote(
  quoteId: string,
  material: string,
  options?: { signal?: AbortSignal },
): Promise<DeriveMaterialResponse> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/derive-material`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ material }),
      signal: options?.signal,
    },
    30_000, // backend hace calculate_quote completo · puede tardar 3-5s
  );
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const err = await response.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      /* ignore parse error */
    }
    throw new ApiError("DERIVE_MATERIAL_FAILED", detail, response.status);
  }
  return (await response.json()) as DeriveMaterialResponse;
}

/* ─── variantes del presupuesto (multi-material) ─────────────────────
   GET /api/quotes/{id}/compare · devuelve el padre + los derivados.
   404 = no hay variantes todavía → lista vacía (no es error). */
export interface QuoteVariant {
  id: string;
  /** Nombre del presupuesto dentro del pedido («Cocina + Isla opción 1»). */
  project?: string;
  material: string;
  total_ars: number;
  total_usd: number;
  status: string;
  /** "obra_material" = presupuestos de la misma obra con distinto material (no son alternativas). */
  quote_kind?: string | null;
}

/** GET /api/quotes/{id}/compare/pdf · PDF comparativo de todas las variantes. */
export async function fetchComparePdf(quoteId: string): Promise<Blob> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/compare/pdf`,
    {},
    60_000,
  );
  if (!response.ok) {
    throw new ApiError("COMPARE_PDF_FAILED", `HTTP ${response.status}`, response.status);
  }
  return await response.blob();
}

export interface DespieceFeedbackPayload {
  action: "edit" | "add" | "delete" | "calc_edit" | "calc_delete";
  reason: string;
  piece_id: string;
  piece_label: string;
  was_flagged: boolean;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
}

/** Guarda por qué el operador corrigió una pieza (un clic). */
export async function sendDespieceFeedback(
  quoteId: string,
  payload: DespieceFeedbackPayload,
): Promise<void> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(quoteId)}/despiece-feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new ApiError("DESPIECE_FEEDBACK_FAILED", `HTTP ${response.status}`, response.status);
  }
}

export type CalcLineAction = "set_price" | "set_qty" | "delete";

/** Corrige a mano una línea del cálculo; el backend recalcula todo por código. */
export async function editCalculationLine(
  quoteId: string,
  key: string,
  action: CalcLineAction,
  value?: number,
): Promise<CalculationResult> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/calculation/lines/${encodeURIComponent(key)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, value: value ?? null }),
    },
  );
  if (!response.ok) {
    const detail = await response.json().then(
      (j) => (typeof j?.detail === "string" ? j.detail : null),
      () => null,
    );
    throw new ApiError(
      detail ?? "EDIT_CALC_LINE_FAILED",
      `HTTP ${response.status}`,
      response.status,
    );
  }
  return withAlertas(await response.json());
}

/** Deshace la corrección de una línea (o `all`) y vuelve al valor calculado. */
export async function restoreCalculationLine(
  quoteId: string,
  key: string,
): Promise<CalculationResult> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/calculation/lines/${encodeURIComponent(key)}`,
    { method: "DELETE" },
  );
  if (!response.ok) {
    const detail = await response.json().then(
      (j) => (typeof j?.detail === "string" ? j.detail : null),
      () => null,
    );
    throw new ApiError(
      detail ?? "RESTORE_CALC_LINE_FAILED",
      `HTTP ${response.status}`,
      response.status,
    );
  }
  return withAlertas(await response.json());
}

export async function listQuoteVariants(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<QuoteVariant[]> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(quoteId)}/compare`, {
    signal: options?.signal,
  });
  if (response.status === 404) return [];
  if (!response.ok) {
    throw new ApiError("VARIANTS_FAILED", `HTTP ${response.status}`, response.status);
  }
  const data = (await response.json()) as { quotes?: Array<Record<string, unknown>> };
  return (data.quotes ?? []).map((q) => ({
    id: String(q.id ?? ""),
    project: typeof q.project === "string" ? q.project : undefined,
    material: typeof q.material === "string" ? q.material : "",
    total_ars: typeof q.total_ars === "number" ? q.total_ars : 0,
    total_usd: typeof q.total_usd === "number" ? q.total_usd : 0,
    status: typeof q.status === "string" ? q.status : "",
    quote_kind: typeof q.quote_kind === "string" ? q.quote_kind : null,
  }));
}

/** PATCH /api/quotes/{id} { project } · persiste la obra editada en /contexto
 * (columna + mirror en breakdown; el backend saca la marca "inferred"). */
export async function patchQuoteProject(
  quoteId: string,
  project: string,
  options?: { signal?: AbortSignal },
): Promise<void> {
  return patchQuoteFields(quoteId, { project }, options);
}

/** PATCH /api/quotes/{id} con los campos del Contexto que sí se guardan:
 * cliente, localidad, plazo (delivery_days), anafe y obra. */
/* ─── Reglas de negocio (Configuración · solo lectura) ─────────────────── */

export interface BusinessRule {
  text: string;
  /** «pantalla»: se edita en Configuración · «archivo»: está en el archivo de configuración pero la
   * pantalla todavía no lo muestra · «fijo»: regla escrita en el código. */
  kind: "pantalla" | "archivo" | "fijo";
  /** Rutas de config.json de las que sale la regla (vacío si es fija). */
  claves?: string[];
}
/* ─── Campos editables · GET/PATCH /api/config/campos ─────────────────── */

export async function getConfigCampos(options?: { signal?: AbortSignal }): Promise<ConfigCampos> {
  const response = await apiFetch(`/api/config/campos`, { signal: options?.signal }, 15_000);
  if (!response.ok) {
    throw new ApiError(
      "CONFIG_LOAD_FAILED",
      `GET /api/config/campos falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as ConfigCampos;
}

/** Lo que dicen los presupuestos buenos de los últimos N meses sobre los rangos del vigía (solo lectura). */
export async function getVigiaCalibracion(
  meses = 12,
  options?: { signal?: AbortSignal },
): Promise<VigiaCalibracion> {
  const response = await apiFetch(
    `/api/admin/vigia/calibracion?meses=${encodeURIComponent(String(meses))}`,
    { signal: options?.signal },
    30_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "VIGIA_CALIBRACION_FAILED",
      `GET /api/admin/vigia/calibracion falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as VigiaCalibracion;
}

/** Guarda solo las rutas que cambiaron. Si el backend rechaza (422) lanza ConfigCamposError con un mensaje por ruta. */
export async function saveConfigCampos(
  cambios: Record<string, ConfigValor>,
): Promise<{ ok: boolean; guardados: string[] }> {
  const response = await apiFetch(
    `/api/config/campos`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cambios }),
    },
    20_000,
  );
  if (response.status === 422) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: { errores?: Record<string, string> };
    };
    throw new ConfigCamposError(body.detail?.errores ?? {});
  }
  if (!response.ok) {
    throw new ApiError(
      "CONFIG_SAVE_FAILED",
      `PATCH /api/config/campos falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as { ok: boolean; guardados: string[] };
}

export interface BusinessRulesSection {
  id: string;
  title: string;
  intro?: string;
  rules: BusinessRule[];
}

export async function getBusinessRulesOverview(): Promise<BusinessRulesSection[]> {
  const response = await apiFetch("/api/reglas-de-negocio");
  if (!response.ok) {
    throw new ApiError(
      "BUSINESS_RULES_FAILED",
      `GET /api/reglas-de-negocio ${response.status}`,
      response.status,
    );
  }
  const data = (await response.json()) as { sections: BusinessRulesSection[] };
  return data.sections;
}

/** Guarda una corrección del Contexto como línea «[Contexto] Etiqueta: valor» en las notas (reemplaza la anterior). */
export async function saveContextNote(id: string, label: string, value: string): Promise<void> {
  const res = await apiFetch(`/api/quotes/${encodeURIComponent(id)}`);
  if (!res.ok) throw new ApiError("NOTE_LOAD_FAILED", `HTTP ${res.status}`, res.status);
  const q = (await res.json()) as { notes?: string | null };
  const prefix = `[Contexto] ${label}:`;
  const lines = (q.notes ?? "").split("\n").filter((l) => l.trim() && !l.startsWith(prefix));
  lines.push(`${prefix} ${value.trim()}`);
  await patchQuoteFields(id, { notes: lines.join("\n") });
}

/** El presupuesto tal como lo devuelve el backend (para el reporte de copiar todo). */
export async function getQuoteRaw(id: string): Promise<Record<string, unknown>> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(id)}`);
  if (!response.ok)
    throw new ApiError("QUOTE_RAW_FAILED", `HTTP ${response.status}`, response.status);
  return (await response.json()) as Record<string, unknown>;
}

/** Planos que el cliente adjuntó y si el pedido ya tiene cálculo (para el botón «Leer planos»). */
export async function getPlansStatus(id: string): Promise<{ files: number; hasCalc: boolean }> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(id)}`);
  if (!response.ok)
    throw new ApiError("PLANS_STATUS_FAILED", `HTTP ${response.status}`, response.status);
  const q = (await response.json()) as {
    source_files?: unknown[] | null;
    quote_breakdown?: unknown;
  };
  return {
    files: Array.isArray(q.source_files) ? q.source_files.length : 0,
    hasCalc: !!q.quote_breakdown,
  };
}

/** Le pide a Valentina que lea los planos adjuntos (corre en segundo plano). Lanza con el motivo si no se puede. */
export async function readPlans(id: string): Promise<void> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(id)}/read-plans`, {
    method: "POST",
  });
  if (!response.ok) {
    const detail = await response
      .json()
      .then((j) => j?.detail as string)
      .catch(() => "");
    throw new ApiError("READ_PLANS_FAILED", detail || `HTTP ${response.status}`, response.status);
  }
}

/** Marca un presupuesto/pedido como visto por el equipo (PATCH /api/quotes/{id}/read). */
export async function markQuoteRead(id: string): Promise<void> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(id)}/read`, {
    method: "PATCH",
  });
  if (!response.ok)
    throw new ApiError("MARK_READ_FAILED", `HTTP ${response.status}`, response.status);
}

/**
 * Borra presupuestos del sistema (DELETE /api/quotes/{id}). Borrar uno borra también los de su misma
 * obra (hermanos por material); por eso un 404 de un id ya borrado en la tanda cuenta como hecho.
 * Los archivos de Google Drive NO se tocan (`keep_drive=true`). Devuelve cuántos pedidos se borraron.
 */
export async function deleteQuotes(ids: string[]): Promise<{ deleted: number; failed: string[] }> {
  let deleted = 0;
  const failed: string[] = [];
  for (const id of ids) {
    try {
      const response = await apiFetch(`/api/quotes/${encodeURIComponent(id)}?keep_drive=true`, {
        method: "DELETE",
      });
      if (response.ok || response.status === 404) deleted += 1;
      else failed.push(id);
    } catch {
      failed.push(id);
    }
  }
  return { deleted, failed };
}

export async function patchQuoteFields(
  quoteId: string,
  fields: {
    client_phone?: string;
    client_email?: string;
    material?: string;
    notes?: string;
    project?: string;
    client_name?: string;
    localidad?: string;
    delivery_days?: string;
    anafe?: boolean;
  },
  options?: { signal?: AbortSignal },
): Promise<void> {
  let response: Response;
  try {
    response = await apiFetch(
      `/api/quotes/${encodeURIComponent(quoteId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(fields),
        signal: options?.signal,
      },
      30_000,
    );
  } catch (err) {
    if (err instanceof TypeError) {
      throw new ApiError(
        "QUOTE_PATCH_FAILED",
        "No se pudo guardar la obra. Revisá tu conexión.",
        0,
      );
    }
    throw err;
  }
  if (!response.ok) {
    let detail = "No se pudo guardar la obra.";
    try {
      const err = await response.json();
      const d = err?.detail;
      if (Array.isArray(d)) {
        const msg = d[0]?.msg;
        detail = typeof msg === "string" && msg ? msg : "La obra no es válida";
      } else if (typeof d === "string" && d) {
        detail = d;
      } else {
        detail = `HTTP ${response.status}`;
      }
    } catch {
      detail = `HTTP ${response.status}`;
    }
    throw new ApiError("QUOTE_PATCH_FAILED", detail, response.status);
  }
}

/* ─── reopenContext · vuelve al Paso 2 para completar datos (POST /reopen-context) ─── */
export async function reopenContext(quoteId: string): Promise<void> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/reopen-context`,
    { method: "POST" },
    30_000,
  );
  if (response.ok) return;
  let detail = `HTTP ${response.status}`;
  try {
    const body = await response.json();
    if (typeof body?.detail === "string" && body.detail) detail = body.detail;
  } catch {
    /* sin cuerpo */
  }
  throw new ApiError("REOPEN_CONTEXT_FAILED", detail, response.status);
}

/* ─── confirmarAnomalias · el operador confirma medidas raras del vigía (POST /anomalias/confirmar) ───
   422 anomalia_no_abierta → la medida cambió y la alerta ya no es esa (hay que recargar). 409 → presupuesto enviado. */
export async function confirmarAnomalias(quoteId: string, claves: string[]): Promise<void> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/anomalias/confirmar`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ claves }),
    },
    30_000,
  );
  if (response.ok) return;
  let detail: unknown = null;
  try {
    detail = (await response.json())?.detail;
  } catch {
    /* sin cuerpo */
  }
  if (response.status === 409)
    throw new ApiError("PRESUPUESTO_ENVIADO", "presupuesto_enviado", 409);
  if (
    response.status === 422 &&
    detail &&
    typeof detail === "object" &&
    (detail as { code?: string }).code === "anomalia_no_abierta"
  )
    throw new ApiError("ANOMALIA_NO_ABIERTA", "anomalia_no_abierta", 422);
  throw new ApiError(
    "CONFIRMAR_ANOMALIAS_FAILED",
    typeof detail === "string" ? detail : `HTTP ${response.status}`,
    response.status,
  );
}

/* ─── confirmContext · Paso 2 ─────────────────────────────────────────
   POST /api/quotes/{id}/context/confirm. 422 contexto_incompleto → ContextIncompleteError
   con la lista de faltantes (el backend no guarda nada a medias). */
/** PATCH /quotes/{id}/context/ambientes · guarda al tocar lo contestado por ambiente y lo pasa a los otros
 * presupuestos del pedido. No confirma nada; un error acá no frena al operador (queda en el navegador). */
export async function saveContextAmbientes(
  quoteId: string,
  ambientes: Array<{ clave: string; pileta?: string; zocalo?: string; anafe?: boolean }>,
): Promise<void> {
  await apiFetch(`/api/quotes/${encodeURIComponent(quoteId)}/context/ambientes`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ambientes }),
  });
}

export async function confirmContext(
  quoteId: string,
  data: ContextConfirmInput,
  options?: { signal?: AbortSignal },
): Promise<void> {
  let response: Response;
  try {
    response = await apiFetch(
      `/api/quotes/${encodeURIComponent(quoteId)}/context/confirm`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
        signal: options?.signal,
      },
      30_000,
    );
  } catch (err) {
    if (err instanceof TypeError) {
      throw new ApiError(
        "CONTEXT_CONFIRM_FAILED",
        "No se pudo confirmar el contexto. Revisá tu conexión.",
        0,
      );
    }
    throw err;
  }
  if (response.ok) return;
  let body: {
    detail?: { code?: string; faltantes?: ContextIncompleteError["faltantes"] } | string;
  } | null = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  const d = body?.detail;
  if (response.status === 422 && d && typeof d === "object" && d.code === "contexto_incompleto") {
    throw new ContextIncompleteError(d.faltantes ?? []);
  }
  throw new ApiError(
    "CONTEXT_CONFIRM_FAILED",
    typeof d === "string" && d ? d : `HTTP ${response.status}`,
    response.status,
  );
}

/** Materiales del catálogo parecidos a lo que escribe el operador (nunca inventa). */
export async function suggestMaterials(
  q: string,
  options?: { signal?: AbortSignal },
): Promise<string[]> {
  const texto = q.trim();
  if (texto.length < 2) return [];
  try {
    const response = await apiFetch(
      `/api/materials/suggest?q=${encodeURIComponent(texto)}`,
      { signal: options?.signal },
      10_000,
    );
    if (!response.ok) return [];
    const data = (await response.json()) as { opciones?: string[] };
    return data.opciones ?? [];
  } catch {
    return [];
  }
}

/* ─── getCalculationForQuote · Sprint 4 calculation-real-wire ────────────
   GET /api/quotes/{id}/calculation · backend serializa `quote_breakdown`
   al shape `CalculationResult` (residential top-level · edificio out-of-scope
   con status="pending" + summary específico). `triggerCalculation` y
   `applyAutoFix` siguen mock-only (deuda explícita · sub-PR aparte). */

import type { CalculationResult } from "./types";

/** Garantiza `alertas` (el backend viejo no lo manda). */
function withAlertas(data: CalculationResult): CalculationResult {
  return { ...data, alertas: data.alertas ?? [] };
}

export async function getCalculationForQuote(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<CalculationResult> {
  const response = await apiFetch(`/api/quotes/${encodeURIComponent(quoteId)}/calculation`, {
    signal: options?.signal,
    bearerToken: options?.bearerToken ?? null,
  });
  if (!response.ok) {
    throw new ApiError(
      "GET_CALCULATION_FAILED",
      `GET /api/quotes/{id}/calculation ${response.status}`,
      response.status,
    );
  }
  return withAlertas(await response.json());
}

/* ─── Gmail (conectar la casilla de pedidos) ─────────────────────────── */

export interface GmailStatus {
  configured: boolean;
  connected: boolean;
  email: string | null;
}

export async function getGmailStatus(): Promise<GmailStatus> {
  const response = await apiFetch("/api/gmail/status");
  if (!response.ok)
    throw new ApiError("GMAIL_STATUS_FAILED", `HTTP ${response.status}`, response.status);
  return (await response.json()) as GmailStatus;
}

/** URL de Google a la que hay que mandar al navegador. */
export async function getGmailConnectUrl(): Promise<string> {
  const response = await apiFetch("/api/gmail/connect");
  if (!response.ok)
    throw new ApiError("GMAIL_CONNECT_FAILED", `HTTP ${response.status}`, response.status);
  return ((await response.json()) as { url: string }).url;
}

export async function disconnectGmail(): Promise<void> {
  const response = await apiFetch("/api/gmail/disconnect", { method: "POST" });
  if (!response.ok)
    throw new ApiError("GMAIL_DISCONNECT_FAILED", `HTTP ${response.status}`, response.status);
}

export interface GmailRequest {
  id: string;
  from_name: string;
  from_email: string;
  subject: string;
  received_at: string | null;
  resumen: string;
  snippet: string;
  attachments: { filename: string; mime: string; size: number }[];
  status: string;
  quote_id: string | null;
}

export interface GmailSyncResult {
  revisados: number;
  pedidos_nuevos: number;
  sin_clasificar: number;
  pendientes: number;
}

export async function listGmailRequests(): Promise<GmailRequest[]> {
  const response = await apiFetch("/api/gmail/requests");
  if (!response.ok)
    throw new ApiError("GMAIL_REQUESTS_FAILED", `HTTP ${response.status}`, response.status);
  return (await response.json()) as GmailRequest[];
}

/** Revisa la casilla (puede tardar: la IA clasifica cada mail nuevo). 409 "reconectar" = permiso vencido. */
export async function syncGmail(): Promise<GmailSyncResult> {
  const response = await apiFetch("/api/gmail/sync", { method: "POST" }, 120_000);
  if (!response.ok) {
    const detail = await response
      .json()
      .then((j) => j?.detail as string)
      .catch(() => "");
    throw new ApiError(
      detail === "reconectar" ? "GMAIL_RECONNECT" : "GMAIL_SYNC_FAILED",
      `HTTP ${response.status}`,
      response.status,
    );
  }
  return (await response.json()) as GmailSyncResult;
}

export async function dismissGmailRequest(id: string): Promise<void> {
  const response = await apiFetch(`/api/gmail/requests/${encodeURIComponent(id)}/dismiss`, {
    method: "POST",
  });
  if (!response.ok)
    throw new ApiError("GMAIL_DISMISS_FAILED", `HTTP ${response.status}`, response.status);
}

/* ─── Gmail → presupuesto ─────────────────────────────────────────────
   Baja el texto y los adjuntos del mail y los pasa por el mismo camino que
   el brief del operador (createDraftQuote: crea el presupuesto y la IA lee
   el plano). Después marca el pedido como convertido. El operador termina
   en la revisión del contexto/despiece, como siempre. */
// Mail → presupuesto ya creado sin confirmar: el reintento lo reusa (mientras no se recargue la página).
const gmailSinConfirmar = new Map<string, string>();

export async function createQuoteFromGmail(id: string): Promise<string> {
  const base = `/api/gmail/requests/${encodeURIComponent(id)}`;
  const briefRes = await apiFetch(`${base}/brief`, {}, 60_000);
  if (!briefRes.ok) {
    throw new ApiError(
      briefRes.status === 409 ? "GMAIL_RECONNECT" : "GMAIL_BRIEF_FAILED",
      `HTTP ${briefRes.status}`,
      briefRes.status,
    );
  }
  const brief = (await briefRes.json()) as {
    brief_text: string;
    attachments: { index: number; filename: string; mime: string }[];
  };

  const files: File[] = [];
  for (const a of brief.attachments) {
    const res = await apiFetch(`${base}/attachments/${a.index}`, {}, 90_000);
    if (!res.ok) throw new ApiError("GMAIL_ATTACHMENT_FAILED", `HTTP ${res.status}`, res.status);
    files.push(new File([await res.blob()], a.filename, { type: a.mime }));
  }

  const [planFile, ...photos] = files;
  const draft = await createDraftQuote(
    {
      planFile: planFile ?? null,
      photos: photos.length ? photos : undefined,
      briefText: brief.brief_text,
    },
    {
      existingQuoteId: gmailSinConfirmar.get(id),
      onCreated: (quoteId) => gmailSinConfirmar.set(id, quoteId),
    },
  ).catch((err) => {
    // El presupuesto pendiente ya no existe: la próxima vez se crea uno nuevo.
    if (err instanceof ApiError && err.status === 404) gmailSinConfirmar.delete(id);
    throw err;
  });
  gmailSinConfirmar.delete(id);

  const link = await apiFetch(`${base}/quote`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ quote_id: draft.id }),
  });
  if (!link.ok) console.warn("[gmail] no se pudo marcar el pedido como presupuesto", link.status);
  return draft.id;
}

/* ─── Opciones del presupuesto (pileta, anafe, tomas, regrueso, colocación) ───────────
   GET/PATCH /api/quotes/{id}/options · el recálculo lo hace el servidor por código. */

export interface QuoteOptions {
  pileta: string | null;
  pileta_qty: number;
  pileta_modelo: string | null;
  anafe: boolean;
  tomas_qty: number;
  regrueso_ml: number;
  colocacion: boolean;
}

export interface QuoteOptionsResponse {
  calculated: boolean;
  options: QuoteOptions | null;
  pileta_modelos: Array<{ sku: string; name: string }>;
}

export async function getQuoteOptions(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<QuoteOptionsResponse> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/options`,
    { signal: options?.signal },
    20_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "OPTIONS_LOAD_FAILED",
      "No se pudieron cargar las opciones.",
      response.status,
    );
  }
  return (await response.json()) as QuoteOptionsResponse;
}

export async function patchQuoteOptions(
  quoteId: string,
  changes: Partial<{
    pileta: string;
    pileta_sku: string;
    pileta_qty: number;
    anafe: boolean;
    tomas_qty: number;
    regrueso_ml: number;
    colocacion: boolean;
  }>,
  options?: { signal?: AbortSignal },
): Promise<{ total_ars: number | null; total_usd: number | null; warnings: string[] }> {
  const response = await apiFetch(
    `/api/quotes/${encodeURIComponent(quoteId)}/options`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(changes),
      signal: options?.signal,
    },
    30_000,
  );
  if (!response.ok) {
    let detail = "No se pudieron guardar las opciones.";
    try {
      const err = await response.json();
      if (typeof err?.detail === "string") detail = err.detail;
    } catch {
      /* sin cuerpo */
    }
    const friendly: Record<string, string> = {
      sin_calculo: "Todavía no hay un cálculo para cambiarle las opciones.",
      despiece_pendiente: "El despiece todavía no está confirmado.",
      sin_cambios: "No cambiaste nada.",
      falta_modelo_pileta: "Elegí el modelo de la pileta.",
      cantidad_invalida: "La cantidad no es válida.",
      medida_invalida: "La medida no es válida.",
      pileta_invalida: "El tipo de pileta no es válido.",
    };
    throw new ApiError("OPTIONS_SAVE_FAILED", friendly[detail] ?? detail, response.status);
  }
  return await response.json();
}

/** Métricas mensuales de la IA y veredicto «¿conviene un modelo propio?» (solo lectura). */
export async function getIaMetricas(
  meses = 6,
  options?: { signal?: AbortSignal },
): Promise<IaMetricas> {
  const response = await apiFetch(
    `/api/admin/ia-metricas?meses=${encodeURIComponent(String(meses))}`,
    { signal: options?.signal },
    30_000,
  );
  if (!response.ok) {
    throw new ApiError(
      "IA_METRICAS_FAILED",
      `GET /api/admin/ia-metricas falló (${response.status})`,
      response.status,
    );
  }
  return (await response.json()) as IaMetricas;
}

/* ─── Paso 2 por ambiente · /api/quotes/{id}/pedido… ─────────────────────
   Todos devuelven el pedido completo (el backend es la fuente de verdad). Los errores
   vienen como `detail:{code,…}` → PedidoApiError; el 422 de confirmar → PedidoIncompletoError. */
import {
  PedidoApiError,
  PedidoIncompletoError,
  type PedidoApi,
  type PedidoApiRespuesta,
  type PedidoConfirmarRespuesta,
  type PedidoMedidaInput,
  type PedidoPatchInput,
} from "./types";

const pedidoPath = (quoteId: string, resto = "") =>
  `/api/quotes/${encodeURIComponent(quoteId)}/pedido${resto}`;

async function pedidoFetch<T>(
  path: string,
  method: "GET" | "POST" | "PATCH" | "DELETE",
  body?: unknown,
  options?: { signal?: AbortSignal },
): Promise<T> {
  let response: Response;
  try {
    response = await apiFetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: options?.signal,
    });
  } catch (err) {
    if (err instanceof TypeError)
      throw new PedidoApiError("sin_conexion", "No hay conexión. Revisá tu internet.", 0);
    throw err;
  }
  if (response.ok) return (await response.json()) as T;
  let data: { detail?: unknown } | null = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  const d = data?.detail;
  if (Array.isArray(d)) {
    // 422 de validación (lista de pydantic): se dice qué dato está mal, no «HTTP 422».
    throw new PedidoApiError("validacion", mensajeValidacion(d), response.status);
  }
  if (d && typeof d === "object") {
    const det = d as Record<string, unknown>;
    if (response.status === 422 && det.code === "pedido_incompleto")
      throw new PedidoIncompletoError((det.faltantes as never) ?? []);
    throw new PedidoApiError(
      String(det.code ?? "error"),
      String(det.mensaje ?? det.message ?? det.code ?? `HTTP ${response.status}`),
      response.status,
      det,
    );
  }
  throw new PedidoApiError(
    "error",
    typeof d === "string" && d ? d : `HTTP ${response.status}`,
    response.status,
  );
}

const CAMPOS_VALIDACION: Record<string, string> = {
  largo_mm: "el largo",
  ancho_mm: "el ancho",
  descripcion: "la descripción",
  material: "el material",
};

/** `detail` de pydantic (lista de `{loc, msg}`) → una frase en castellano. */
export function mensajeValidacion(detail: unknown[]): string {
  const campos: string[] = [];
  for (const it of detail) {
    const loc = (it as { loc?: unknown[] } | null)?.loc;
    const ultimo = Array.isArray(loc) ? String(loc[loc.length - 1] ?? "") : "";
    const nombre = CAMPOS_VALIDACION[ultimo] ?? (ultimo && !/^\d+$/.test(ultimo) ? ultimo : "");
    if (nombre && !campos.includes(nombre)) campos.push(nombre);
  }
  const medidas = campos.some((c) => c === "el largo" || c === "el ancho");
  if (medidas)
    return "La medida no es válida: va en metros, mayor que 0 y hasta 20 m. Revisá el largo y el ancho.";
  return campos.length
    ? `Revisá estos datos: ${campos.join(", ")}.`
    : "Hay datos que no son válidos. Revisalos y probá de nuevo.";
}

export const getPedido = (quoteId: string, options?: { signal?: AbortSignal }) =>
  pedidoFetch<PedidoApiRespuesta>(pedidoPath(quoteId), "GET", undefined, options);

export const patchPedido = (quoteId: string, input: PedidoPatchInput) =>
  pedidoFetch<PedidoApi>(pedidoPath(quoteId), "PATCH", input);

export const addPedidoMaterial = (
  quoteId: string,
  clave: string,
  input: { material: string } | { copiar_de: string },
) =>
  pedidoFetch<PedidoApi>(
    pedidoPath(quoteId, `/ambientes/${encodeURIComponent(clave)}/materiales`),
    "POST",
    input,
  );

export const setPedidoMaterial = (quoteId: string, presupuestoId: string, material: string) =>
  pedidoFetch<PedidoApi>(
    pedidoPath(quoteId, `/presupuestos/${encodeURIComponent(presupuestoId)}`),
    "PATCH",
    { material },
  );

export const deletePedidoPresupuesto = (quoteId: string, presupuestoId: string) =>
  pedidoFetch<PedidoApi & { eliminado?: string; quote_id_actual?: string }>(
    pedidoPath(quoteId, `/presupuestos/${encodeURIComponent(presupuestoId)}`),
    "DELETE",
  );

export const addPedidoMedida = (quoteId: string, clave: string, input: PedidoMedidaInput) =>
  pedidoFetch<PedidoApi>(
    pedidoPath(quoteId, `/ambientes/${encodeURIComponent(clave)}/medidas`),
    "POST",
    input,
  );

export const confirmarPedido = (quoteId: string, input: PedidoPatchInput = {}) =>
  pedidoFetch<PedidoConfirmarRespuesta>(pedidoPath(quoteId, "/confirmar"), "POST", input);

/** Avisa a Valentina que un presupuesto del pedido tiene el contexto confirmado (como la pantalla vieja).
 * Devuelve el texto de rechazo si el agente contestó «Faltan datos del contexto…».
 * Si el chat falla (error HTTP, tope de uso, corte), LANZA: no es «confirmado». */
export async function enviarContextoConfirmado(quoteId: string): Promise<string | null> {
  const stream = streamChat(
    quoteId,
    `[CONTEXT_CONFIRMED]${JSON.stringify({ answers: [] })}`,
    "contexto",
    {
      flow: true,
    },
  );
  const reader = stream.getReader();
  let rechazo: string | null = null;
  let fallo: string | null = null;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value?.type === "text" && value.content?.startsWith("Faltan datos del contexto"))
      rechazo = value.content;
    if (value?.type === "error") fallo = value.content || fallo || "Valentina no pudo responder.";
    if (value?.type === "done" && value.error) fallo = fallo || "Valentina no pudo responder.";
  }
  if (fallo) throw new Error(fallo);
  return rechazo;
}
