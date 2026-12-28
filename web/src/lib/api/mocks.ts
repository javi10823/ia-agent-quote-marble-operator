/**
 * Mock client v2 · Sprint 3 api-integration.
 *
 * Movido desde `lib/api.ts` (split en módulos). Comportamiento idéntico —
 * los 50 E2E corren contra estos mocks por default (sin NEXT_PUBLIC_API_URL).
 * Tipos compartidos viven en `./types`.
 *
 * streamChat extendido (FASE 3.2): emite los 4 event types nuevos
 * (action / context_analysis / dual_read_result / zone_selector) ante
 * keywords de trigger, además del streaming de texto.
 */
import { CANONICAL_QUOTE } from "../mocks/canonicalQuote";
import { DASHBOARD_QUOTES, DASHBOARD_COUNTS, type DashboardQuote } from "../mocks/dashboardDataset";
import {
  ApiError,
  ContextIncompleteError,
  VALIDATION,
  piecesTotalM2,
  type ChatScope,
  type ChatStreamChunk,
  type ContextConfirmInput,
  type ContextData,
  type ContextField,
  type ContextResponse,
  type CreateDraftQuoteInput,
  type CreateDraftQuoteResponse,
  type DashboardKpis,
  type ListQuotesFilters,
  type Piece,
  type PieceList,
  type QuoteHeader,
  type TimelineStep,
} from "./types";

function validateInput(input: CreateDraftQuoteInput): void {
  // Sprint 4 paso-1-chips-brief-libre: planFile opcional (ruta carga manual
  // y text-only). Si presente, validar MIME + tamaño 10MB.
  if (input.planFile) {
    if (
      !VALIDATION.PLAN_MIME.includes(input.planFile.type as (typeof VALIDATION.PLAN_MIME)[number])
    ) {
      throw new ApiError(
        "INVALID_MIME",
        "El plano tiene que ser PDF o imagen (JPG, PNG, WEBP)",
        422,
      );
    }
    if (input.planFile.size > VALIDATION.PLAN_MAX_BYTES) {
      throw new ApiError("FILE_TOO_LARGE", "El plan supera 10MB", 413);
    }
  }
  if (input.photos) {
    if (input.photos.length > VALIDATION.PHOTOS_MAX_COUNT) {
      throw new ApiError("TOO_MANY_PHOTOS", "Máximo 5 fotos", 422);
    }
    for (const photo of input.photos) {
      if (!VALIDATION.PHOTO_MIME.includes(photo.type as "image/jpeg" | "image/png")) {
        throw new ApiError("INVALID_PHOTO_MIME", "Las fotos deben ser JPG o PNG", 422);
      }
      if (photo.size > VALIDATION.PHOTO_MAX_BYTES) {
        throw new ApiError("PHOTO_TOO_LARGE", "Cada foto debe ser menor a 5MB", 413);
      }
    }
  }
  if (input.briefText && input.briefText.length > VALIDATION.BRIEF_MAX_CHARS) {
    throw new ApiError("BRIEF_TOO_LONG", "El brief no puede superar 2000 caracteres", 422);
  }
}

export async function createDraftQuote(
  input: CreateDraftQuoteInput,
  options?: { signal?: AbortSignal; onProgress?: (text: string) => void },
): Promise<CreateDraftQuoteResponse> {
  validateInput(input);
  const latency = 2000 + Math.random() * 3000;
  await new Promise<void>((resolve, reject) => {
    if (options?.signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timeout = setTimeout(resolve, latency);
    const avisos = [
      "📐 Leyendo medidas del plano...",
      "Verificando lectura del plano...",
      "Calculando precios por material...",
    ];
    const avisoTimers = avisos.map((a, i) =>
      setTimeout(() => options?.onProgress?.(a), (latency / avisos.length) * i),
    );
    options?.signal?.addEventListener("abort", () => {
      clearTimeout(timeout);
      avisoTimers.forEach(clearTimeout);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });
  return { id: CANONICAL_QUOTE.id, status: "draft", createdAt: new Date().toISOString() };
}

/* ─── Contexto ───────────────────────────────────────────────────── */

const _contextStore = new Map<string, ContextResponse>();

export function _resetContextStore() {
  _contextStore.clear();
}

async function delay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });
}

export async function getContextForQuote(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<ContextResponse> {
  await delay(150 + Math.random() * 200, options?.signal);
  const existing = _contextStore.get(quoteId);
  if (existing) return existing;
  const { CONTEXT_BY_QUOTE_ID, CANONICAL_CONTEXT_GENERIC } =
    await import("../mocks/canonicalQuote");
  // Sufijo -FALTAN (E2E): el brief y el plano no dieron material, localidad ni anafe.
  const faltan = quoteId.endsWith("-FALTAN");
  // Sufijo -ZOCALO (E2E): todo lo obligatorio está, pero el zócalo no se dijo en ningún lado.
  const sinZocalo = quoteId.endsWith("-ZOCALO");
  // Sufijo -AMBIENTES (E2E): cocina y baño en el mismo pedido; cada uno lleva su pileta y zócalo.
  const conAmbientes = quoteId.endsWith("-AMBIENTES");
  // Sufijo -MATAMBIGUO (E2E): como -AMBIENTES, pero el material del brief es ambiguo («un granito blanco»).
  const matAmbiguo = quoteId.endsWith("-MATAMBIGUO");
  const baseId = faltan
    ? quoteId.slice(0, -"-FALTAN".length)
    : sinZocalo
      ? quoteId.slice(0, -"-ZOCALO".length)
      : conAmbientes
        ? quoteId.slice(0, -"-AMBIENTES".length)
        : matAmbiguo
          ? quoteId.slice(0, -"-MATAMBIGUO".length)
          : quoteId;
  const base = CONTEXT_BY_QUOTE_ID[baseId] ?? CANONICAL_CONTEXT_GENERIC;
  const seeded = JSON.parse(JSON.stringify(base)) as ContextResponse;
  if (faltan) {
    seeded.material = { value: null, origin: "FALTA" };
    seeded.localidad = { value: null, origin: "FALTA" };
    seeded.anafe = { value: false, origin: "FALTA" };
  }
  if (sinZocalo) {
    seeded.zocalo = { value: null, origin: "FALTA" };
    seeded.pileta = { value: null, origin: "FALTA" };
  }
  if (matAmbiguo) {
    seeded.material = {
      value: "Granito Blanco",
      origin: "INFERIDO",
      opciones: [
        "GRANITO BLANCO DALLAS",
        "GRANITO BLANCO DELICATUS",
        "GRANITO BLANCO DALLAS LEATHER",
      ],
    } as ContextResponse["material"];
  }
  if (conAmbientes || matAmbiguo) {
    seeded.pileta = { value: null, origin: "FALTA" };
    seeded.zocalo = { value: null, origin: "FALTA" };
    seeded.ambientes = [
      {
        clave: "cocina",
        etiqueta: "Cocina",
        servicios: ["pileta", "zocalo"],
        piezas: ["Mesada cocina", "Isla"],
        respuestas: {},
      },
      {
        clave: "bano",
        etiqueta: "Baño",
        servicios: ["pileta", "zocalo"],
        piezas: ["Vanitory baño"],
        respuestas: {},
      },
    ];
  }
  _contextStore.set(quoteId, seeded);
  return seeded;
}

export async function saveContextAmbientes(
  _quoteId: string,
  _ambientes: Array<{ clave: string; pileta?: string; zocalo?: string; anafe?: boolean }>,
): Promise<void> {}

export async function confirmarAnomalias(_quoteId: string, _claves: string[]): Promise<void> {
  await delay(150);
}

export async function reopenContext(_quoteId: string): Promise<void> {
  await delay(100);
}

export async function confirmContext(
  quoteId: string,
  data: ContextConfirmInput,
  _options?: { signal?: AbortSignal },
): Promise<void> {
  await delay(120, _options?.signal);
  const faltantes = [
    !data.client_name && {
      code: "falta_client_name",
      campo: "client_name",
      etiqueta: "Cliente",
      mensaje: "Falta indicar: cliente",
    },
    !data.project && {
      code: "falta_project",
      campo: "project",
      etiqueta: "Obra",
      mensaje: "Falta indicar: obra",
    },
    !data.material && {
      code: "falta_material",
      campo: "material",
      etiqueta: "Material",
      mensaje: "Falta indicar: material",
    },
    !data.localidad && {
      code: "falta_localidad",
      campo: "localidad",
      etiqueta: "Localidad",
      mensaje: "Falta indicar: localidad",
    },
    data.anafe === undefined && {
      code: "falta_anafe",
      campo: "anafe",
      etiqueta: "Anafe",
      mensaje: "Falta indicar: anafe",
    },
  ].filter(Boolean) as ContextIncompleteError["faltantes"];
  if (faltantes.length > 0) throw new ContextIncompleteError(faltantes);
}

export async function updateContextForQuote(
  quoteId: string,
  partial: Partial<ContextData>,
  options?: { signal?: AbortSignal },
): Promise<ContextResponse> {
  await delay(120 + Math.random() * 180, options?.signal);
  const current = await getContextForQuote(quoteId);
  const next = { ...current } as Record<keyof ContextData, ContextField>;
  for (const k of Object.keys(partial) as (keyof ContextData)[]) {
    const value = partial[k];
    if (value === undefined) continue;
    next[k] = { value: value as string | number | boolean | null, origin: "EDITADO", edited: true };
  }
  const result = next as ContextResponse;
  _contextStore.set(quoteId, result);
  return result;
}

export async function patchQuoteFields(
  _quoteId: string,
  _fields: Record<string, unknown>,
  _options?: { signal?: AbortSignal },
): Promise<void> {}

export async function patchQuoteProject(
  quoteId: string,
  project: string,
  options?: { signal?: AbortSignal },
): Promise<void> {
  await updateContextForQuote(quoteId, { project }, options);
}

/* ─── Chat scoped (mock SSE via ReadableStream) ──────────────────── */

function pickResponse(scope: ChatScope, message: string, targetPieceId?: string): string {
  const lower = message.toLowerCase();
  if (scope === "despiece") {
    if (targetPieceId === "R2" || lower.includes("bacha") || lower.includes("pileta")) {
      return "Sí, da con margen pero ajustado. Una bacha doble entra en 65cm de ancho útil; si va undermount con rebaje 45° te recomiendo +2cm en R2 y recalculo el m².";
    }
    if (lower.includes("inglete") || lower.includes("corte") || lower.includes("45")) {
      return "El INGLETE del plano lo traduje a CORTE45 donde se unen los brazos de la mesada. Es un corte a 45° — lo cargo como MO en el paso 4.";
    }
    if (lower.includes("zócalo") || lower.includes("zocalo") || lower.includes("alzada")) {
      return "El zócalo y la alzada los calculo por ml real de cada lado. Si alguno no va, lo sacás de la tabla y recalculo el m² total.";
    }
    if (lower.includes("toma")) {
      return "Detecté 2 TOMAS en la alzada (símbolo del plano). Cada toma suma una línea de MO en el paso 4. Si son más o menos, editás la pieza y se ajusta.";
    }
    return "Te ayudo con el despiece. Click en la fila de la pieza que quieras revisar y te explico de dónde saqué cada medida.";
  }
  if (scope === "contexto") {
    if (lower.includes("anafe")) {
      return "Marqué anafe porque en el plano se ve el dibujo del símbolo en la mesada. Si no es así, lo desmarcás vos y se recalcula la MO en el paso 3.";
    }
    if (lower.includes("descuento") || lower.includes("arquitec")) {
      return "Cueto-Heredia matchea con architects.json (5% sobre material importado). Lo aplico solo en el material que sea importado, no sobre la MO ni el flete.";
    }
    if (lower.includes("pileta") || lower.includes("bacha")) {
      return "Inferí pileta empotrada porque el brief dice que la trae el cliente. Si fuera apoyada cambia el corte y tengo que rehacer despiece.";
    }
    if (lower.includes("material") || lower.includes("silestone")) {
      return "Silestone Blanco Norte salió del brief textual. Es engineered importado, así que aplica descuento arquitecta y NO tiene merma cero (sintéticos sí mermean a diferencia de Negro Brasil).";
    }
  }
  return "Te puedo ayudar con eso. Decime qué campo querés revisar y te explico de dónde lo saqué.";
}

/** Card events plausibles según keywords del mensaje (matchean shapes reales). */
function mockCardEvents(scope: ChatScope, message: string): ChatStreamChunk[] {
  const lower = message.toLowerCase();
  const events: ChatStreamChunk[] = [];
  if (lower.includes("plano") || lower.includes("leé") || lower.includes("medidas")) {
    events.push({ type: "action", content: "📐 Leyendo medidas del plano…" });
    events.push({
      type: "dual_read_result",
      content: JSON.stringify({
        sectores: [
          { id: "S1", tipo: "cocina", tramos: [], m2_total: { valor: 6.5, status: "ok" } },
        ],
        requires_human_review: false,
        source: "DUAL",
        view_type: "planta",
      }),
    });
  }
  if (scope === "contexto" && (lower.includes("contexto") || lower.includes("analiz"))) {
    events.push({
      type: "context_analysis",
      content: JSON.stringify({
        data_known: ["cliente", "material"],
        assumptions: ["pileta empotrada"],
        tech_detections: [{ field: "anafe" }],
        pending_questions: [],
        sector_summary: "cocina U + isla",
      }),
    });
  }
  if (lower.includes("zona") || lower.includes("dónde") || lower.includes("donde")) {
    events.push({
      type: "zone_selector",
      content: JSON.stringify({
        image_url: "/files/mock/page_1.jpg",
        page_num: 1,
        instruction: "Dibujá un rectángulo sobre la zona a revisar.",
      }),
    });
  }
  return events;
}

export function streamChat(
  _quoteId: string,
  message: string,
  scope: ChatScope,
  options?: { signal?: AbortSignal; targetPieceId?: string; flow?: boolean },
): ReadableStream<ChatStreamChunk> {
  const text = pickResponse(scope, message, options?.targetPieceId);
  const tokens = text.split(/(\s+)/);
  const cards = mockCardEvents(scope, message);

  return new ReadableStream<ChatStreamChunk>({
    async start(controller) {
      try {
        // Card events de tool-use ANTES del texto (igual que el backend real).
        for (const card of cards) {
          await delay(60 + Math.random() * 60, options?.signal);
          controller.enqueue(card);
        }
        for (const token of tokens) {
          await delay(50 + Math.random() * 50, options?.signal);
          controller.enqueue({ type: "text", content: token });
        }
        controller.enqueue({ type: "done" });
        controller.close();
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          controller.close();
          return;
        }
        controller.enqueue({ type: "error", message: "stream-error" });
        controller.close();
      }
    },
  });
}

/* ─── Dashboard ──────────────────────────────────────────────────── */

function matchesFilters(quote: DashboardQuote, filters?: ListQuotesFilters): boolean {
  if (!filters) return true;
  if (filters.statuses && filters.statuses.length > 0) {
    if (!filters.statuses.includes(quote.status)) return false;
  }
  if (filters.search) {
    const needle = filters.search.toLowerCase();
    if (!quote.client.toLowerCase().includes(needle)) return false;
  }
  if (filters.kpi === "expire-soon") {
    const expireSoon =
      (quote.status === "sent" && (quote.daysToExpire ?? 999) <= 7) || quote.status === "expired";
    if (!expireSoon) return false;
  }
  if (filters.kpi === "no-response") {
    if (quote.status !== "sent" || quote.lastActivityDays <= 5) return false;
  }
  return true;
}

export async function listQuotes(
  filters?: ListQuotesFilters,
  options?: { signal?: AbortSignal },
): Promise<DashboardQuote[]> {
  await delay(200 + Math.random() * 300, options?.signal);
  return DASHBOARD_QUOTES.filter((q) => matchesFilters(q, filters));
}

export async function getDashboardKpis(options?: { signal?: AbortSignal }): Promise<DashboardKpis> {
  await delay(100 + Math.random() * 150, options?.signal);
  const expireSoonQuotes = DASHBOARD_QUOTES.filter(
    (q) => (q.status === "sent" && (q.daysToExpire ?? 999) <= 7) || q.status === "expired",
  );
  const noResponseQuotes = DASHBOARD_QUOTES.filter(
    (q) => q.status === "sent" && q.lastActivityDays > 5,
  );
  const pendingAction = new Set([
    ...expireSoonQuotes.map((q) => q.id),
    ...noResponseQuotes.map((q) => q.id),
  ]).size;
  return {
    expireSoon: expireSoonQuotes.length,
    noResponse: noResponseQuotes.length,
    pendingAction,
    counts: DASHBOARD_COUNTS,
  };
}

/* ─── Quote header ───────────────────────────────────────────────── */

const GENERIC_QUOTE_HEADER: Omit<QuoteHeader, "id"> = {
  client: "Cliente sin identificar",
  clientFull: "PROYECTO SIN ASIGNAR",
  material: "—",
  m2: 0,
  status: "draft",
};

export async function getQuoteMetadata(
  quoteId: string,
  // Sprint 4 ssr-auth: `bearerToken` se acepta en la signature compartida
  // con real.ts pero el mock lo ignora (no hace fetch al backend).
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<QuoteHeader> {
  await delay(80 + Math.random() * 120, options?.signal);

  // Sprint 4 paso-5-c-generado · sufijo `-GENERATED` en el quoteId hereda
  // los datos del baseId pero retorna `status: "sent"` para que el SSR del
  // paso-5 renderee el estado C en lugar del A. Mock-only trigger E2E
  // (mismo patrón que `-ERROR` del paso-4 PR #465 y `-REJECTED`/`-FLAGGED`
  // del despiece PR #468).
  const generatedSuffix = "-GENERATED";
  const baseIdForGenerated = quoteId.endsWith(generatedSuffix)
    ? quoteId.slice(0, -generatedSuffix.length)
    : null;
  if (baseIdForGenerated) {
    const base = DASHBOARD_QUOTES.find((q) => q.id === baseIdForGenerated);
    if (base) {
      return {
        id: quoteId,
        client: base.client,
        clientFull: base.clientFull,
        material: base.material,
        m2: base.m2,
        status: "sent",
      };
    }
  }

  // Sprint 4 paso-5-d-revision-v2 · sufijo `-REVISING` hereda del baseId
  // con status "sent" (v1 sigue oficial). El SSR seedea el estado D directo
  // via `getPdfGeneratedInfo` (v1 canon presente) + `initialRevising=true`
  // en `PdfView` que renderea el drawer al primer paint.
  const revisingSuffix = "-REVISING";
  const baseIdForRevising = quoteId.endsWith(revisingSuffix)
    ? quoteId.slice(0, -revisingSuffix.length)
    : null;
  if (baseIdForRevising) {
    const base = DASHBOARD_QUOTES.find((q) => q.id === baseIdForRevising);
    if (base) {
      return {
        id: quoteId,
        client: base.client,
        clientFull: base.clientFull,
        material: base.material,
        m2: base.m2,
        status: "sent",
      };
    }
  }

  const found = DASHBOARD_QUOTES.find((q) => q.id === quoteId);
  if (found) {
    return {
      id: found.id,
      client: found.client,
      clientFull: found.clientFull,
      material: found.material,
      m2: found.m2,
      status: found.status,
    };
  }
  return { id: quoteId, ...GENERIC_QUOTE_HEADER };
}

export async function getValentinaBriefSummary(
  quoteId: string,
  _options?: { signal?: AbortSignal },
): Promise<string> {
  await delay(60 + Math.random() * 100, _options?.signal);
  const { BRIEF_SUMMARY_BY_QUOTE_ID, BRIEF_SUMMARY_GENERIC } =
    await import("../mocks/canonicalQuote");
  return BRIEF_SUMMARY_BY_QUOTE_ID[quoteId] ?? BRIEF_SUMMARY_GENERIC;
}

/* ─── Piezas / despiece ──────────────────────────────────────────── */

const _piecesStore = new Map<string, PieceList>();

export function _resetPiecesStore() {
  _piecesStore.clear();
}

function deepClonePieces(pieces: Piece[]): Piece[] {
  return JSON.parse(JSON.stringify(pieces)) as Piece[];
}

function clonePieceList(list: PieceList): PieceList {
  return JSON.parse(JSON.stringify(list)) as PieceList;
}

function buildDoneTimeline(count: number, totalM2: number): TimelineStep[] {
  return [
    { step: 1, label: "Inventario", state: "done", detail: "piezas identificadas desde el plano" },
    { step: 2, label: "Paredes y libres", state: "done", detail: "perímetro vs piezas libres" },
    { step: 3, label: "Medidas", state: "done", detail: "cotas en mm convertidas a cm" },
    {
      step: 4,
      label: "Verificación",
      state: "done",
      detail: `${count} piezas confirmadas · ${totalM2.toFixed(2)} m²`,
    },
  ];
}

function buildFailedTimeline(): TimelineStep[] {
  return [
    { step: 1, label: "Inventario", state: "failed", detail: "sin brief ni contexto" },
    { step: 2, label: "Paredes y libres", state: "pending" },
    { step: 3, label: "Medidas", state: "pending" },
    { step: 4, label: "Verificación", state: "pending" },
  ];
}

async function seedPieceList(quoteId: string): Promise<PieceList> {
  const { PIECES_BY_QUOTE_ID, TIMELINE_BY_QUOTE_ID } = await import("../mocks/canonicalQuote");

  // Sprint 3 error-states · sufijos de trigger E2E (mismo patrón que -ERROR
  // del paso-4 PR #465). El canónico (PRES-2026-018) provee los datos base.
  const isRejected = quoteId.endsWith("-REJECTED");
  const isFlagged = quoteId.endsWith("-FLAGGED");
  const isSinContexto = quoteId.endsWith("-SINCONTEXTO");
  const isVigia = quoteId.endsWith("-VIGIA");
  const baseId = isRejected
    ? quoteId.slice(0, -"-REJECTED".length)
    : isFlagged
      ? quoteId.slice(0, -"-FLAGGED".length)
      : isSinContexto
        ? quoteId.slice(0, -"-SINCONTEXTO".length)
        : isVigia
          ? quoteId.slice(0, -"-VIGIA".length)
          : quoteId;

  const canon = PIECES_BY_QUOTE_ID[baseId] ?? PIECES_BY_QUOTE_ID[quoteId];
  if (canon && canon.length > 0) {
    const pieces = deepClonePieces(canon);
    const total = piecesTotalM2(pieces);
    const base: PieceList = {
      pieces,
      status: "done",
      timeline: TIMELINE_BY_QUOTE_ID[baseId] ?? buildDoneTimeline(pieces.length, total),
      warnings: [],
      summary: {
        detected: {
          sectores: 1,
          mesadas: pieces.filter(
            (p) => p.type !== "zocalo" && p.type !== "alzada" && p.type !== "faldon",
          ).length,
          m2: Math.round(total * 100) / 100,
          zocalo_ml: 0,
          alzada_ml: 0,
          faldones: 0,
          faldon_ml: 0,
        },
        gaps: [
          {
            kind: "medidas",
            piece_ids: pieces.slice(0, 1).map((p) => p.id),
            reason: "1 medida por confirmar",
            detail: ["El plano tiene dos cotas distintas: tomé la mayor."],
            severity: "revisar",
          },
        ],
        assumed: [
          "sin frentín",
          "sin alzada",
          "zócalo solo donde el plano lo marca",
          "patas de 90 cm",
        ],
        // Sufijo -SINCONTEXTO (E2E): presupuesto viejo que llegó al Paso 3 sin material ni localidad.
        contexto_incompleto: isSinContexto
          ? [
              {
                code: "falta_material",
                campo: "material",
                etiqueta: "Material",
                mensaje: "Falta indicar: material",
              },
              {
                code: "falta_localidad",
                campo: "localidad",
                etiqueta: "Localidad",
                mensaje: "Falta indicar: localidad",
              },
            ]
          : [],
        questions: _ANSWERED_QUOTES.has(quoteId)
          ? []
          : [
              {
                id: "isla_profundidad",
                label: "Profundidad de la isla",
                question: "¿Qué profundidad tiene la isla?",
                options: [
                  { value: "0.60", label: "0.60 m (estándar residencial)" },
                  { value: "0.70", label: "0.70 m" },
                ],
                recommended: "0.60",
                detail_placeholder: null,
              },
            ],
        status: {
          level: "revisar",
          bloqueantes: 0,
          a_revisar: 1,
          preguntas: _ANSWERED_QUOTES.has(quoteId) ? 0 : 1,
          pendientes: _ANSWERED_QUOTES.has(quoteId) ? 1 : 2,
          next_action: _ANSWERED_QUOTES.has(quoteId)
            ? "1 cosa antes de confirmar"
            : "2 cosas antes de confirmar",
        },
      },
    };
    if (isRejected) base.rejected = true;
    // Sufijo -VIGIA (E2E): el vigía avisa de una pieza con medida rara (sin bloquear nada).
    if (isVigia) {
      base.alertas = [
        {
          codigo: "LARGO_PIEZA",
          pieza_id: "R2",
          ambiente: "cocina",
          texto: "Revisá: “Bacha” mide 6,20 m de largo; en cocina lo normal es hasta 5,50 m.",
          valor: 6.2,
          min: null,
          max: 5.5,
        },
        {
          codigo: "AMBIENTE_M2",
          pieza_id: null,
          ambiente: "cocina",
          texto: "Revisá: la cocina dio 9,40 m²; lo normal es entre 1,50 y 8,00 m².",
          valor: 9.4,
          min: 1.5,
          max: 8,
        },
      ];
    }
    if (isFlagged) {
      // Preset del chat flagged · mockup 17 literal (4 mensajes sobre R5).
      const { CHAT_FLAGGED_PRESET_018 } = await import("../mocks/canonicalQuote");
      base.chatFlagged = CHAT_FLAGGED_PRESET_018;
    }
    return base;
  }
  return {
    pieces: [],
    status: "failed",
    timeline: buildFailedTimeline(),
    warnings: ["Valentina no pudo proponer un despiece — cargá el brief o completá a mano."],
  };
}

export async function listPiecesForQuote(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<PieceList> {
  await delay(500 + Math.random() * 300, options?.signal);
  const existing = _piecesStore.get(quoteId);
  if (existing) return clonePieceList(existing);
  const seeded = await seedPieceList(quoteId);
  _piecesStore.set(quoteId, seeded);
  return clonePieceList(seeded);
}

async function ensureList(quoteId: string): Promise<PieceList> {
  const existing = _piecesStore.get(quoteId);
  if (existing) return existing;
  const seeded = await seedPieceList(quoteId);
  _piecesStore.set(quoteId, seeded);
  return seeded;
}

const _ANSWERED_QUOTES = new Set<string>();

export async function answerPendingQuestions(
  quoteId: string,
  _answers: Array<{ id: string; value: string; label?: string; detail?: string }>,
  _options?: { signal?: AbortSignal; note?: string },
): Promise<PieceList> {
  _ANSWERED_QUOTES.add(quoteId);
  _piecesStore.delete(quoteId); // fuerza rearmar el resumen sin las preguntas ya respondidas
  return listPiecesForQuote(quoteId);
}

export async function updatePieceForQuote(
  quoteId: string,
  pieceId: string,
  partial: Partial<Piece>,
  options?: { signal?: AbortSignal },
): Promise<Piece> {
  await delay(120 + Math.random() * 160, options?.signal);
  const list = await ensureList(quoteId);
  const idx = list.pieces.findIndex((p) => p.id === pieceId);
  if (idx === -1) {
    throw new ApiError("PIECE_NOT_FOUND", `Pieza ${pieceId} no existe en ${quoteId}`, 404);
  }
  const current = list.pieces[idx];
  const nextOrigin = current.origin === "AGREGADO_MANUAL" ? current.origin : "EDITADO";
  const updated: Piece = {
    ...current,
    ...partial,
    id: current.id,
    origin: nextOrigin,
    edited: true,
  };
  list.pieces[idx] = updated;
  _piecesStore.set(quoteId, list);
  return { ...updated };
}

function nextPieceId(pieces: Piece[]): string {
  let max = 0;
  for (const p of pieces) {
    const m = /^R(\d+)$/.exec(p.id);
    if (m) max = Math.max(max, Number(m[1]));
  }
  return `R${max + 1}`;
}

export async function addPieceForQuote(
  quoteId: string,
  piece: Omit<Piece, "id" | "origin" | "confidence" | "extracted_from">,
  options?: { signal?: AbortSignal },
): Promise<Piece> {
  await delay(120 + Math.random() * 160, options?.signal);
  const list = await ensureList(quoteId);
  const created: Piece = {
    ...piece,
    id: nextPieceId(list.pieces),
    origin: "AGREGADO_MANUAL",
    edited: true,
  };
  list.pieces.push(created);
  _piecesStore.set(quoteId, list);
  return { ...created };
}

export async function deletePieceForQuote(
  quoteId: string,
  pieceId: string,
  options?: { signal?: AbortSignal },
): Promise<void> {
  await delay(120 + Math.random() * 160, options?.signal);
  const list = await ensureList(quoteId);
  list.pieces = list.pieces.filter((p) => p.id !== pieceId);
  _piecesStore.set(quoteId, list);
}

export async function regenerateDespiece(
  quoteId: string,
  options?: { signal?: AbortSignal; mode?: "all" | "keep-edits" },
): Promise<PieceList> {
  await delay(700 + Math.random() * 500, options?.signal);
  const fresh = await seedPieceList(quoteId);
  if (options?.mode === "keep-edits") {
    const previous = _piecesStore.get(quoteId);
    const kept = (previous?.pieces ?? []).filter(
      (p) => p.edited === true || p.origin === "AGREGADO_MANUAL",
    );
    const keptIds = new Set(kept.map((p) => p.id));
    fresh.pieces = [...fresh.pieces.filter((p) => !keptIds.has(p.id)), ...kept];
  }
  _piecesStore.set(quoteId, fresh);
  return clonePieceList(fresh);
}

/* ─── Cálculo (paso 4) ───────────────────────────────────────────── */

const _calcStore = new Map<string, import("./types").CalculationResult>();

export function _resetCalcStore() {
  _calcStore.clear();
}

/* ─── derive material · stubs Sprint 4 derive-material-ui-wire ──────── */

export async function getMaterialsList(options?: {
  signal?: AbortSignal;
}): Promise<import("./real").MaterialOption[]> {
  await delay(300, options?.signal);
  return [
    { brand: "silestone", name: "SILESTONE BLANCO NORTE", sku: "SILESTONENORTE", thickness_mm: 20 },
    { brand: "silestone", name: "SILESTONE ETHER GLOW", sku: "SILGLOW", thickness_mm: 20 },
    { brand: "purastone", name: "PURASTONE MILK WHITE", sku: "PURAMILK", thickness_mm: 20 },
    { brand: "dekton", name: "DEKTON KELYA", sku: "DEKKELYA", thickness_mm: 12 },
    { brand: "neolith", name: "NEOLITH CALACATTA GOLD", sku: "NEOCALA", thickness_mm: 12 },
  ];
}

export async function deriveMaterialForQuote(
  quoteId: string,
  material: string,
  options?: { signal?: AbortSignal },
): Promise<import("./real").DeriveMaterialResponse> {
  await delay(800, options?.signal);
  return {
    ok: true,
    quote_id: `mock-derived-${Date.now()}`,
    material,
    total_ars: 0,
    total_usd: 0,
    derived_from: quoteId,
  };
}

export async function fetchComparePdf(_quoteId: string): Promise<Blob> {
  return new Blob([], { type: "application/pdf" });
}

export async function sendDespieceFeedback(
  _quoteId: string,
  _payload: import("./real").DespieceFeedbackPayload,
): Promise<void> {}

/* Maqueta: sin backend no hay líneas corregibles; devuelve el cálculo tal cual. */
export async function editCalculationLine(
  quoteId: string,
  _key: string,
  _action: import("./real").CalcLineAction,
  _value?: number,
): Promise<import("./types").CalculationResult> {
  return getCalculationForQuote(quoteId);
}

export async function restoreCalculationLine(
  quoteId: string,
  _key: string,
): Promise<import("./types").CalculationResult> {
  return getCalculationForQuote(quoteId);
}

export async function listQuoteVariants(
  quoteId: string,
  _options?: { signal?: AbortSignal },
): Promise<import("./real").QuoteVariant[]> {
  // Sufijo -MATAMBIGUO (E2E): el pedido de 4 presupuestos (cocina+isla y vanitory, cada uno en dos materiales).
  if (quoteId.endsWith("-MATAMBIGUO")) {
    const base = quoteId.slice(0, -"-MATAMBIGUO".length);
    const v = (n: number, project: string, material: string, total_ars = 0) => ({
      id: n === 1 ? quoteId : `${base}-V${n}`,
      project,
      material,
      total_ars,
      total_usd: 0,
      status: "draft",
      quote_kind: "obra_material",
    });
    return [
      v(1, "Cocina + Isla opción 1", "SILESTONE BLANCO NORTE"),
      v(2, "Cocina + Isla opción 2", "Granito Blanco"),
      v(3, "Vanitory opción 1", "MARMOL CARRARA EXTRA", 177282),
      v(4, "Vanitory opción 2", "GRANITO VERDE UBATUBA"),
    ];
  }
  return [];
}

/**
 * GET calculation para un quote. Fallback gracioso desde el inicio
 * (lección Sprint 3 día 3): IDs desconocidos (UUIDs del backend real,
 * web-XXX, etc.) → `CANONICAL_CALCULATION_GENERIC` en lugar de undefined.
 *
 * Sprint 4 wire chat-driven: el backend produce `dual_read_result` +
 * `context_analysis` durante el chat; el cálculo se deriva. Por ahora
 * mock con cifras del mockup 07-paso4-A-v4.
 */
export async function getCalculationForQuote(
  quoteId: string,
  options?: { signal?: AbortSignal; bearerToken?: string | null },
): Promise<import("./types").CalculationResult> {
  await delay(180 + Math.random() * 220, options?.signal);
  const cached = _calcStore.get(quoteId);
  if (cached) return cached;
  const {
    CALCULATIONS_BY_QUOTE_ID,
    CANONICAL_CALCULATION_GENERIC,
    CANONICAL_CALCULATION_018_PATCH_ERROR,
  } = await import("../mocks/canonicalQuote");
  // Trigger E2E del estado B (mockup 08 · validation error post-PATCH).
  // En backend real lo dispara el server con un patch inconsistente; acá
  // un sufijo `-ERROR` en el quoteId lo alcanza desde tests.
  if (quoteId.endsWith("-ERROR")) {
    const seeded = JSON.parse(
      JSON.stringify(CANONICAL_CALCULATION_018_PATCH_ERROR),
    ) as import("./types").CalculationResult;
    seeded.quoteId = quoteId;
    _calcStore.set(quoteId, seeded);
    return seeded;
  }
  // Sufijo -VIGIA (E2E): el vigía avisa de medidas raras y de un precio lejos del catálogo (sin bloquear nada).
  const isVigia = quoteId.endsWith("-VIGIA");
  const baseId = isVigia ? quoteId.slice(0, -"-VIGIA".length) : quoteId;
  const base = CALCULATIONS_BY_QUOTE_ID[baseId] ?? CANONICAL_CALCULATION_GENERIC;
  const seeded = JSON.parse(JSON.stringify(base)) as import("./types").CalculationResult;
  if (isVigia) {
    seeded.quoteId = quoteId;
    seeded.alertas = [
      {
        codigo: "LARGO_PIEZA",
        pieza_id: "R2",
        ambiente: "cocina",
        texto: "Revisá: “Bacha” mide 6,20 m de largo; en cocina lo normal es hasta 5,50 m.",
        valor: 6.2,
        min: null,
        max: 5.5,
      },
      {
        codigo: "PRECIO_CATALOGO",
        pieza_id: null,
        ambiente: null,
        texto: "Revisá: el material está a USD 720/m², 40 % más que en el catálogo (USD 514/m²).",
        valor: 720,
        min: 488,
        max: 540,
      },
    ];
  }
  _calcStore.set(quoteId, seeded);
  return seeded;
}

/** Simula re-cálculo (toolbar "↻ Re-calcular"). */
export async function triggerCalculation(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").CalculationResult> {
  await delay(800 + Math.random() * 400, options?.signal);
  _calcStore.delete(quoteId);
  return getCalculationForQuote(quoteId, options);
}

/** Auto-fix del estado B (botón "✕ Eliminar merma"). */
export async function applyAutoFix(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").CalculationResult> {
  await delay(300 + Math.random() * 200, options?.signal);
  const { CANONICAL_CALCULATION_018 } = await import("../mocks/canonicalQuote");
  const fresh = JSON.parse(
    JSON.stringify(CANONICAL_CALCULATION_018),
  ) as import("./types").CalculationResult;
  fresh.quoteId = quoteId;
  _calcStore.set(quoteId, fresh);
  return fresh;
}

// ─── Sprint 3 observability-per-row · mockup 13 ───
// Audit snapshot mock con fallback gracioso desde el inicio.
// Datos LITERALES del mockup 13-audit-banner-on.html (model claude-sonnet-4,
// tokens 1842/612, latency 4.2s, trace q_8f2a, prompt despiece.v3.2,
// temp 0.2 seed fixed, cache 84%, 4 eventos del despiece flow).

const _auditByQuote: Record<string, import("./types").AuditSnapshot> = {
  "PRES-2026-018": {
    lastCall: {
      model: "claude-sonnet-4",
      scope: "despiece · 5 piezas + contexto confirmado",
      tokensIn: 1842,
      tokensOut: 612,
      latencyMs: 4200,
    },
    trace: {
      traceId: "q_8f2a",
      promptVersion: "despiece.v3.2",
      temperature: "0.2 · seed fixed",
      cacheHitPct: 84,
    },
    events: [
      { timestamp: "10:04:12", name: "contexto.confirm" },
      { timestamp: "10:04:14", name: "despiece.draft.start" },
      { timestamp: "10:04:18", name: "despiece.draft.partial", detail: "5/7" },
      { timestamp: "10:04:22", name: "despiece.draft.calc", detail: "R6, R7" },
    ],
  },
  "PRES-2026-017": {
    lastCall: {
      model: "claude-sonnet-4",
      scope: "calculo · particular · IVA on",
      tokensIn: 1124,
      tokensOut: 389,
      latencyMs: 2800,
    },
    trace: {
      traceId: "q_4c1e",
      promptVersion: "calculo.v2.4",
      temperature: "0.2 · seed fixed",
      cacheHitPct: 72,
    },
    events: [
      { timestamp: "09:51:08", name: "contexto.confirm" },
      { timestamp: "09:51:09", name: "despiece.confirm" },
      { timestamp: "09:51:11", name: "calculo.draft.start" },
      { timestamp: "09:51:13", name: "calculo.draft.done", detail: "OK" },
    ],
  },
};

const _auditGeneric: import("./types").AuditSnapshot = {
  lastCall: {
    model: "—",
    scope: "—",
    tokensIn: 0,
    tokensOut: 0,
    latencyMs: 0,
  },
  trace: {
    traceId: "—",
    promptVersion: "—",
    temperature: "—",
    cacheHitPct: 0,
  },
  events: [],
  // Fix-up #2 · marca snapshot como vacío · esconde tray/banner/note (UX
  // rota mostrar 3 cols de em-dash + 0 tokens + 0 eventos). El AUDIT toggle
  // y el aud-trail per-row del paso-4 NO dependen de este flag.
  isEmpty: true,
};

/**
 * Snapshot del audit-tray para un quote. Mock-only · fallback gracioso para
 * IDs desconocidos (UUID/web-XXX) que devuelve el snapshot generic en em-dash
 * con `isEmpty: true`. Sprint 4: wire al backend cuando exponga la metadata.
 */
export async function getAuditSnapshot(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").AuditSnapshot> {
  await delay(120 + Math.random() * 120, options?.signal);

  // Sprint 3 error-states · sufijos heredan el snapshot del baseId con
  // marcador adicional `· rejected` en el trace (decisión Javi G del mockup
  // 15: "Tu feedback se guarda como trace q_8f2a · rejected").
  const isRejected = quoteId.endsWith("-REJECTED");
  const isFlagged = quoteId.endsWith("-FLAGGED");
  if (isRejected || isFlagged) {
    const baseId = quoteId.slice(0, -(isRejected ? "-REJECTED" : "-FLAGGED").length);
    const base = _auditByQuote[baseId];
    if (base) {
      const clone: import("./types").AuditSnapshot = JSON.parse(JSON.stringify(base));
      if (isRejected) clone.trace.traceId = `${clone.trace.traceId} · rejected`;
      if (isFlagged) clone.trace.traceId = `${clone.trace.traceId} · flagged`;
      return clone;
    }
  }

  // Sprint 4 paso-5-c-generado · sufijo `-GENERATED` hereda el snapshot del
  // baseId · sin marcador adicional. Permite que el AuditTray siga visible
  // en estado C cuando el usuario activa AUDIT ON.
  if (quoteId.endsWith("-GENERATED")) {
    const baseId = quoteId.slice(0, -"-GENERATED".length);
    const base = _auditByQuote[baseId];
    if (base) {
      return JSON.parse(JSON.stringify(base)) as import("./types").AuditSnapshot;
    }
  }

  // Sprint 4 paso-5-d-revision-v2 · sufijo `-REVISING` también hereda del
  // baseId (estado D usa el mismo trace_id v1 que el AuditTray exhibe).
  if (quoteId.endsWith("-REVISING")) {
    const baseId = quoteId.slice(0, -"-REVISING".length);
    const base = _auditByQuote[baseId];
    if (base) {
      return JSON.parse(JSON.stringify(base)) as import("./types").AuditSnapshot;
    }
  }

  return _auditByQuote[quoteId] ?? _auditGeneric;
}

// ─── Sprint 4 paso-5-pdf-preview · mockup 18 ─────────────────────────────
// Trace del PDF v1 con fallback gracioso para IDs desconocidos (UUID/web-XXX).
export async function getPdfTrace(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").PdfTrace> {
  await delay(100 + Math.random() * 120, options?.signal);
  const { PDF_TRACE_BY_QUOTE_ID, CANONICAL_PDF_TRACE_GENERIC } =
    await import("../mocks/canonicalQuote");
  return PDF_TRACE_BY_QUOTE_ID[quoteId] ?? CANONICAL_PDF_TRACE_GENERIC;
}

// ─── Sprint 4 paso-5-c-generado · mockup 20 ────────────────────────────────
// Mock del POST /api/quotes/{id}/generate. Mock-only · wire real al endpoint
// del backend en sprint-4/paso-5-pdf-real-wire posterior (requiere
// quote.quote_breakdown persistido en DB · paso-1-real).

const _generatedStore = new Map<string, import("./types").PdfGeneratedInfo>();

export function _resetGeneratedStore() {
  _generatedStore.clear();
}

const _generatedByQuote: Record<string, import("./types").PdfGeneratedInfo> = {
  "PRES-2026-018": {
    pdfUrl:
      "/quotes/2026/PRES-2026-018/Cueto-Heredia Arquitectura - Silestone Blanco Norte - 03.05.2026.pdf",
    excelUrl:
      "/quotes/2026/PRES-2026-018/Cueto-Heredia Arquitectura - Silestone Blanco Norte - 03.05.2026.xlsx",
    driveUrl: "https://drive.google.com/drive/folders/PRES-2026-018-mock",
    driveFolderPath: "/Presupuestos/2026/05-mayo/",
    pdfSizeKb: 926,
    excelSizeKb: 142,
    generatedAtIso: "2026-05-03T18:42:00-03:00",
    generatedAtDisplay: "03.05.2026 18:42",
    generatedBy: "Marina",
    traceId: "op-2026-0847-a3f9c1",
    driveId: "1aB2cD…xZ9",
  },
  "PRES-2026-017": {
    pdfUrl: "/quotes/2026/PRES-2026-017/Familia Pereyra - Silestone Blanco Norte - 03.05.2026.pdf",
    excelUrl:
      "/quotes/2026/PRES-2026-017/Familia Pereyra - Silestone Blanco Norte - 03.05.2026.xlsx",
    driveUrl: "https://drive.google.com/drive/folders/PRES-2026-017-mock",
    driveFolderPath: "/Presupuestos/2026/05-mayo/",
    pdfSizeKb: 718,
    excelSizeKb: 124,
    generatedAtIso: "2026-04-22T11:08:00-03:00",
    generatedAtDisplay: "22.04.2026 11:08",
    generatedBy: "Marina",
    traceId: "op-2026-0792-c4e2b8",
    driveId: "1xY9zT…aQ4",
  },
};

const _generatedGeneric: import("./types").PdfGeneratedInfo = {
  pdfUrl: "/quotes/2026/generated/quote.pdf",
  excelUrl: "/quotes/2026/generated/quote.xlsx",
  driveUrl: "https://drive.google.com/drive/folders/quote-mock",
  driveFolderPath: "/Presupuestos/2026/05-mayo/",
  pdfSizeKb: 800,
  excelSizeKb: 130,
  generatedAtIso: new Date(2026, 4, 3, 12, 0, 0).toISOString(),
  generatedAtDisplay: "03.05.2026 12:00",
  generatedBy: "—",
  traceId: "—",
  driveId: "—",
};

/**
 * Dispara la generación del PDF/Excel + upload a Drive. Mock-only.
 *
 * - `-ERROR` suffix en quoteId → throw (E2E del error path del modal).
 * - cualquier otro id → 800-1500ms delay + retorna info canónica o genérica
 *   (fallback gracioso para IDs desconocidos).
 *
 * Side effect: guarda en `_generatedStore` para que `getPdfGeneratedInfo`
 * la sirva en SSR del estado C.
 */
export async function triggerPdfGeneration(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").PdfGeneratedInfo> {
  await delay(800 + Math.random() * 700, options?.signal);
  if (quoteId.endsWith("-ERROR")) {
    throw new Error("No se pudo generar el presupuesto · servicio Drive caído (mock-only).");
  }
  const baseId = quoteId.endsWith("-GENERATED") ? quoteId.slice(0, -"-GENERATED".length) : quoteId;
  const info = _generatedByQuote[baseId] ?? _generatedGeneric;
  _generatedStore.set(quoteId, info);
  return info;
}

/**
 * Lookup del estado generado · sin delay porque corre en SSR junto con
 * `getQuoteMetadata`. Devuelve null cuando el quote nunca disparó generate
 * en esta sesión · el estado C SSR se sirve del canon por baseId cuando el
 * suffix `-GENERATED` está presente (mock determinístico).
 */
export async function getPdfGeneratedInfo(
  quoteId: string,
  _options?: { signal?: AbortSignal },
): Promise<import("./types").PdfGeneratedInfo | null> {
  // 1) State persistido en sesión (post-triggerPdfGeneration).
  const stored = _generatedStore.get(quoteId);
  if (stored) return stored;
  // 2) Trigger E2E SSR · `-GENERATED` suffix resuelve canon directamente.
  if (quoteId.endsWith("-GENERATED")) {
    const baseId = quoteId.slice(0, -"-GENERATED".length);
    return _generatedByQuote[baseId] ?? _generatedGeneric;
  }
  // 3) Sprint 4 paso-5-d-revision-v2 · sufijo `-REVISING` también seedea v1
  // generado · el estado D muestra v1 oficial intacta + drawer comparando v2.
  if (quoteId.endsWith("-REVISING")) {
    const baseId = quoteId.slice(0, -"-REVISING".length);
    return _generatedByQuote[baseId] ?? _generatedGeneric;
  }
  return null;
}

// ─── Sprint 4 paso-5-d-revision-v2 · mockup 21 ─────────────────────────────
// Datos canon del side-by-side diff del drawer. 6 rows literales del mockup
// para PRES-2026-018 · 4 con cambio (Vigencia, Datos envío, Notas, Subtotal
// MO) + 2 sin cambio (Anticipo, Plazo). Mock-only · sub-PR
// `paso-5-v2-editable` posterior wirea inputs editables al sidebar.

const _v2DiffByQuote: Record<string, import("./types").PdfV2RevisionData> = {
  "PRES-2026-018": {
    diffCount: 4,
    unchangedCount: 2,
    rows: [
      {
        field: "Vigencia",
        v1Value: "7 días",
        v2Value: "15 días",
        trace: "↳ era 7 días",
        display: "mono",
      },
      {
        field: "Anticipo",
        v1Value: "50%",
        v2Value: "50%",
        display: "mono",
      },
      {
        field: "Plazo entrega",
        v1Value: "10–12 días hábiles",
        v2Value: "10–12 días hábiles",
        display: "mono",
      },
      {
        field: "Datos de envío",
        v1Value: "Belgrano, CABA · 4° piso (con ascensor)",
        v2Value:
          "Belgrano, CABA · 4° piso · ascensor de servicio · contacto en obra: Marcos +54 11 6234-9087",
        trace: "↳ ampliado: ascensor de servicio + contacto",
        display: "text",
      },
      {
        field: "Notas internas",
        v1Value: "— vacío",
        v2Value: "cliente pidió piso anti-mancha · agregar a producción",
        trace: "↳ nuevo · antes vacío",
        display: "text",
        v1Empty: true,
      },
      {
        field: "Subtotal MO",
        v1Value: "$494.190",
        v2Value: "$498.450",
        trace: "↳ era $494.190 · +$4.260 · corrección manual de colocación",
        display: "mono",
        variant: "money",
      },
    ],
    summary: [
      { field: "Vigencia", prev: "7 →", outcome: "15 días" },
      {
        field: "Datos de envío",
        outcome: "ampliados con ascensor de servicio y contacto en obra",
      },
      { field: "Notas internas", outcome: "agregadas (anti-mancha)" },
      { field: "Subtotal MO", prev: "corrección manual", outcome: "+$4.260" },
    ],
  },
  "PRES-2026-017": {
    diffCount: 1,
    unchangedCount: 5,
    rows: [
      { field: "Vigencia", v1Value: "10 días", v2Value: "10 días", display: "mono" },
      { field: "Anticipo", v1Value: "60%", v2Value: "60%", display: "mono" },
      {
        field: "Plazo entrega",
        v1Value: "15 días hábiles",
        v2Value: "15 días hábiles",
        display: "mono",
      },
      {
        field: "Datos de envío",
        v1Value: "Rosario, zona sur",
        v2Value: "Rosario, zona sur",
        display: "text",
      },
      {
        field: "Notas internas",
        v1Value: "— vacío",
        v2Value: "— vacío",
        display: "text",
        v1Empty: true,
      },
      {
        field: "Subtotal MO",
        v1Value: "$258.430",
        v2Value: "$262.190",
        trace: "↳ +$3.760 · ajuste de flete",
        display: "mono",
        variant: "money",
      },
    ],
    summary: [{ field: "Subtotal MO", prev: "ajuste flete", outcome: "+$3.760" }],
  },
};

const _v2DiffGeneric: import("./types").PdfV2RevisionData = {
  diffCount: 0,
  unchangedCount: 0,
  rows: [],
  summary: [],
};

/** Devuelve el diff side-by-side canon para el estado D · fallback gracioso
 * a generic vacío para IDs desconocidos. Soporta sufijo `-REVISING`.
 *
 * Fix-up PR #474 bug 2: tolerar formas cortas del ID (`PRES-018` →
 * `PRES-2026-018`). Sin esto, una URL con la forma corta caía al genérico
 * vacío y la tabla mostraba "0 con cambio · 0 sin cambio". */
export async function getPdfV2DiffData(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").PdfV2RevisionData> {
  await delay(80 + Math.random() * 120, options?.signal);
  const stripped = quoteId.endsWith("-REVISING") ? quoteId.slice(0, -"-REVISING".length) : quoteId;
  // Lookup directo · luego intentar normalizar PRES-018 → PRES-2026-018.
  const direct = _v2DiffByQuote[stripped];
  if (direct) return direct;
  const shortMatch = /^PRES-(\d{3})$/.exec(stripped);
  if (shortMatch) {
    const candidate = `PRES-2026-${shortMatch[1]}`;
    if (_v2DiffByQuote[candidate]) return _v2DiffByQuote[candidate];
  }
  return _v2DiffGeneric;
}

/** Mock del flow de generación v2 · misma signature que `triggerPdfGeneration`
 * (PR #473) pero retorna info con filenames suffix `v2.pdf/v2.xlsx`. */
export async function triggerPdfV2Generation(
  quoteId: string,
  options?: { signal?: AbortSignal },
): Promise<import("./types").PdfGeneratedInfo> {
  await delay(800 + Math.random() * 700, options?.signal);
  if (quoteId.endsWith("-ERROR")) {
    throw new Error("No se pudo generar v2 · servicio Drive caído (mock-only).");
  }
  const baseId = quoteId.endsWith("-REVISING") ? quoteId.slice(0, -"-REVISING".length) : quoteId;
  const v1 = _generatedByQuote[baseId] ?? _generatedGeneric;
  // Variante v2: filenames con suffix " v2" antes de la extensión + nuevo traceId.
  const v2: import("./types").PdfGeneratedInfo = {
    ...v1,
    pdfUrl: v1.pdfUrl.replace(/\.pdf$/i, " v2.pdf"),
    excelUrl: v1.excelUrl.replace(/\.xlsx$/i, " v2.xlsx"),
    generatedAtIso: "2026-05-05T12:18:00-03:00",
    generatedAtDisplay: "05.05.2026 12:18",
    traceId: v1.traceId.replace(/-a3f9c1$/, "-b9d2e7"),
  };
  _generatedStore.set(quoteId, v2);
  return v2;
}

/* ─── getAuditLog mock · Sprint 4 audit-trail-copy ─────────────────────
   Canon mock con datos realistas para PRES-2026-018 + fallback genérico
   para cualquier otro ID. Patrón id-tolerance (lección #44): forma corta
   PRES-018 también resuelve. */

import type { AuditLogResponse, AuditLogEventItem } from "./types";

function _mockEvents(baseIso: string): AuditLogEventItem[] {
  const base = new Date(baseIso).getTime();
  const at = (deltaMs: number) => new Date(base + deltaMs).toISOString();
  return [
    {
      created_at: at(0),
      event_type: "quote.created",
      source: "router",
      summary: "Quote created (status=draft)",
      payload: { status: "draft" },
      success: true,
    },
    {
      created_at: at(12),
      event_type: "chat.message_sent",
      source: "router",
      summary: "Operator sent chat message (423 chars, 1 plan_file)",
      payload: { message_chars: 423, plan_files_count: 1 },
      success: true,
    },
    {
      created_at: at(234),
      event_type: "agent.stream_started",
      source: "agent",
      summary: "Stream started · turn=0",
      payload: {},
      success: true,
      turn_index: 0,
    },
    {
      created_at: at(890),
      event_type: "agent.tool_called",
      source: "agent",
      summary: "Tool read_plan called",
      payload: { tool_name: "read_plan" },
      success: true,
    },
    {
      created_at: at(12456),
      event_type: "agent.tool_result",
      source: "agent",
      summary: "Tool read_plan returned ok",
      payload: { tool_name: "read_plan", ok: true },
      success: true,
      elapsed_ms: 11566,
    },
    {
      created_at: at(13123),
      event_type: "agent.tool_result",
      source: "agent",
      summary: "Tool catalog_lookup returned ok",
      payload: { tool_name: "catalog_lookup", ok: true },
      success: true,
      elapsed_ms: 233,
    },
    {
      created_at: at(24890),
      event_type: "quote.calculated",
      source: "agent",
      summary: "Breakdown calculated · 5 sectors",
      payload: { breakdown_keys: ["sectors", "mo_items", "total_ars"] },
      success: true,
    },
    {
      created_at: at(25012),
      event_type: "docs.generated",
      source: "agent",
      summary: "PDF + Excel generated",
      payload: { pdf_url: "/files/PRES-2026-018/quote.pdf" },
      success: true,
    },
  ];
}

const _auditLogByQuote: Record<string, AuditLogResponse> = {};

function _buildAuditMock(quoteId: string): AuditLogResponse {
  const base = "2026-05-03T18:42:00-03:00";
  return {
    meta: {
      quote_id: quoteId,
      status: "sent",
      client_name: "Cueto-Heredia Arquitectura",
      project: "cocina U + isla · Belgrano",
      material: "Silestone Blanco Norte",
      total_ars: 660739,
      total_usd: 1538,
      created_at: base,
      updated_at: "2026-05-03T19:00:00-03:00",
    },
    input_message:
      "Hola Marina, te paso el plano de cocina del depto de Belgrano (familia Cueto). Es Silestone Blanco Norte 20mm como en los otros 3 trabajos del estudio.",
    plan_files: ["cocina_cueto-heredia_2026-03-25.pdf"],
    events: _mockEvents(base),
    events_total: 8,
    events_truncated: false,
    chat_duration_ms: 24778,
    tokens: {
      input_tokens: 12847,
      output_tokens: 3421,
      cache_read_tokens: 8200,
      cache_write_tokens: 1024,
      cost_usd: 0.087,
      iterations: 4,
      models_used: ["opus", "sonnet"],
    },
    tools_used: [
      { tool_name: "read_plan", count: 1, total_ms: 11566, error_count: 0 },
      { tool_name: "catalog_lookup", count: 8, total_ms: 1840, error_count: 0 },
      { tool_name: "generate_documents", count: 1, total_ms: 6333, error_count: 0 },
    ],
    quote_breakdown: {
      sectors: [{ id: "S1", tipo: "cocina" }],
      mo_items: [{ sku: "COLOCACION", qty: 6.5 }],
      total_ars: 660739,
      total_usd: 1538,
    },
    errors: [],
  };
}

_auditLogByQuote["PRES-2026-018"] = _buildAuditMock("PRES-2026-018");
_auditLogByQuote["PRES-2026-017"] = _buildAuditMock("PRES-2026-017");

export async function getAuditLog(
  quoteId: string,
  options?: { signal?: AbortSignal; full?: boolean },
): Promise<AuditLogResponse> {
  await delay(120 + Math.random() * 180, options?.signal);
  // Soporta sufijos -GENERATED / -REVISING (resuelven al baseId canon).
  let baseId = quoteId;
  for (const suffix of ["-GENERATED", "-REVISING", "-EXPIRED"]) {
    if (baseId.endsWith(suffix)) baseId = baseId.slice(0, -suffix.length);
  }
  // Id tolerance: forma corta `PRES-018` → `PRES-2026-018`
  if (_auditLogByQuote[baseId]) return _auditLogByQuote[baseId];
  const shortMatch = /^PRES-(\d{3})$/.exec(baseId);
  if (shortMatch) {
    const candidate = `PRES-2026-${shortMatch[1]}`;
    if (_auditLogByQuote[candidate]) return _auditLogByQuote[candidate];
  }
  // Fallback gracioso: quote desconocido devuelve mock vacío con quote_id
  return {
    meta: {
      quote_id: quoteId,
      status: "draft",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    },
    plan_files: [],
    events: [],
    events_total: 0,
    events_truncated: false,
    tokens: {
      input_tokens: 0,
      output_tokens: 0,
      cache_read_tokens: 0,
      cache_write_tokens: 0,
      cost_usd: 0,
      iterations: 0,
      models_used: [],
    },
    tools_used: [],
    errors: [],
  };
}

/* ─── Catalog config · sub-PR 22.2.a config-ui-page ──────────────────
   Store in-memory que refleja el shape REAL de api/catalog/config.json
   (lección #60). Solo expone los campos editables del scope + algunos
   bloques representativos para que el adapter no rompa.

   Para tests: _resetCatalogConfigStore() restaura defaults canónicos.
*/

import type { CatalogConfig } from "./types";

const _catalogConfigDefaults: CatalogConfig = {
  iva: { multiplier: 1.21, percentage: 21 },
  delivery_days: { default: 30 },
  measurements: {
    default_depth: 0.6,
    default_zocalo_height: 0.05,
    default_alzada_height: 0.6,
    default_faldon_height: 0.05,
  },
  defaults: {
    _comment: "Mock fixture · shape REAL del config.json",
    colocacion_particulares: true,
    sin_pileta_cobra_agujero: true,
    forma_pago: "Contado",
  },
  company: {
    name: "D'ANGELO",
    subtitle: "MARMOLERIA",
    address: "SAN NICOLAS 1160",
    phone: "341-3082996",
    email: "marmoleriadangelo@gmail.com",
  },
  conditions: { general: "", payment: "" },
};

let _catalogConfigStore: CatalogConfig = structuredClone(_catalogConfigDefaults);

export async function getCatalogConfig(): Promise<CatalogConfig> {
  return structuredClone(_catalogConfigStore);
}

export async function updateCatalogConfig(
  content: CatalogConfig,
): Promise<{ ok: boolean; catalog: string }> {
  _catalogConfigStore = structuredClone(content);
  return { ok: true, catalog: "config" };
}

/* ─── Campos editables (espejo de api/app/modules/config_ui/campos.py) ─── */
import type { ConfigCampo, ConfigCampos, ConfigValor, IaMetricas, VigiaCalibracion } from "./types";

const _DESC = "Este % aplica tanto al descuento arquitecto como al descuento cantidad por volumen, según moneda del material.";
const _c = (
  id: string, ruta: string, seccion: string, etiqueta: string, tipo: ConfigCampo["tipo"],
  defecto: ConfigCampo["defecto"], ayuda: string, minimo: number | null = null, maximo: number | null = null,
  paso: number | null = null,
): ConfigCampo => ({ id, ruta, seccion, etiqueta, tipo, ayuda, minimo, maximo, paso, defecto, oculto: false, valor: defecto });

const _camposDefaults: ConfigCampos = {
  secciones: [
    { id: "mesada", titulo: "Defaults de mesada", abierta: true },
    { id: "operativos", titulo: "Defaults operativos", abierta: true },
    { id: "descuentos", titulo: "Descuentos", abierta: false },
    { id: "costing", titulo: "Costing", abierta: false },
    { id: "edificios", titulo: "Edificios", abierta: false },
    { id: "materiales", titulo: "Materiales y placas", abierta: false },
    { id: "paso2", titulo: "Paso 2: datos del pedido", abierta: false },
    { id: "mano_de_obra", titulo: "Códigos de mano de obra", abierta: false },
    { id: "avanzado", titulo: "Avanzado: IA y modo taller", abierta: false },
    { id: "pdf", titulo: "Textos del PDF", abierta: false },
    { id: "vigia", titulo: "Avisos de medidas raras", abierta: false },
  ],
  campos: [
    _c("vigia_activo", "vigia.activo", "vigia", "Avisar medidas raras", "si_no", true, "Activado: el sistema avisa en pantalla cuando una medida o un precio parece raro. Nunca bloquea nada."),
    _c("vigia_cocina_m2_min", "vigia.ambientes.cocina.m2_min", "vigia", "Cocina: m² mínimos", "numero", 1.5, "Avisa si la cocina suma menos m² que esto.", 0, 100, 0.1),
    _c("vigia_cocina_m2_max", "vigia.ambientes.cocina.m2_max", "vigia", "Cocina: m² máximos", "numero", 8, "Avisa si la cocina suma más m² que esto.", 0, 100, 0.1),
    _c("default_zocalo_height", "measurements.default_zocalo_height", "mesada", "Alto de zócalo (m)", "metros", 0.05, "Default master D'Angelo = 5cm", 0.01, 0.3, 0.01),
    _c("default_alzada_height", "measurements.default_alzada_height", "mesada", "Alto de alzada (m)", "metros", 0.6, "Default cuando brief no especifica = 60cm", 0.05, 1.5, 0.01),
    _c("default_faldon_height", "measurements.default_faldon_height", "mesada", "Alto de faldón (m)", "metros", 0.05, "Cuando el plano no lo escribe. Estándar de cocina = 5cm", 0.01, 0.5, 0.01),
    _c("default_pata_height", "measurements.default_pata_height", "mesada", "Alto de patas de isla (m)", "metros", 0.9, "Cuando no se pregunta el alto de las patas de la isla se asume este. Estándar = 90cm", 0.3, 1.2, 0.01),
    _c("default_depth", "measurements.default_depth", "mesada", "Profundidad de mesada (m)", "metros", 0.6, "Default 60cm cuando brief no aclara", 0.2, 1.5, 0.01),
    _c("forma_pago", "defaults.forma_pago", "operativos", "Forma de pago default", "texto", "Contado", "Texto que aparece en el PDF"),
    _c("colocacion_particulares", "defaults.colocacion_particulares", "operativos", "Colocación incluida para particulares", "si_no", true, "Edificios siempre van sin colocación (regla aparte)"),
    _c("sin_pileta_cobra_agujero", "defaults.sin_pileta_cobra_agujero", "operativos", '"Sin pileta" sigue cobrando el agujero', "si_no", true, 'Sí: "sin pileta" significa que el cliente la trae (se cobra el agujero y pegado). No: no hay pileta y no se cobra nada de pileta.'),
    _c("discount_imported_percentage", "discount.imported_percentage", "descuentos", "Descuento material importado %", "porcentaje", 5, _DESC, 0, 50, 0.5),
    _c("discount_national_percentage", "discount.national_percentage", "descuentos", "Descuento material nacional %", "porcentaje", 8, _DESC, 0, 50, 0.5),
    _c("discount_building_percentage", "discount.building_percentage", "descuentos", "Descuento edificio %", "porcentaje", 18, "Aplicado cuando es_edificio=true Y m² ≥ Edificio mínimo m².", 0, 50, 0.5),
    _c("discount_building_min_m2_threshold", "discount.building_min_m2_threshold", "descuentos", "Edificio mínimo m²", "numero", 15, "Umbral para que el descuento edificio se aplique automáticamente.", 0, 100, 1),
    _c("discount_min_m2_threshold", "discount.min_m2_threshold", "descuentos", "Cantidad mínimo m² (no-arquitecto/no-edificio)", "numero", 6, "Umbral para que el descuento por cantidad se aplique automáticamente (regla > 6m²).", 0, 100, 1),
    _c("merma_small_piece_threshold_m2", "merma.small_piece_threshold_m2", "costing", "Umbral merma (m²)", "numero", 1, "Piezas por debajo de este umbral se consideran retazos a efectos de merma.", 0, 10, 0.1),
    _c("colocacion_min_quantity", "colocacion.min_quantity", "costing", "Colocación: mínimo cobrado (m²)", "numero", 1, "Si la obra mide menos que esto, igual se cobra este mínimo de colocación.", 0, 10, 0.1),
    _c("merma_fraccion_sobrante", "merma.fraccion_sobrante", "costing", "Parte del desperdicio que se cobra como sobrante", "numero", 0.5, "0,5 = la mitad del desperdicio, al mismo precio del material. 0 = no se cobra sobrante.", 0, 1, 0.05),
    _c("flete_fraccion_pulido_extra", "flete.fraccion_pulido_extra", "costing", "Pulido de cantos extra (parte del flete)", "numero", 0.5, "En localidades lejanas con colocación se suma un pulido que cuesta esta parte del flete (0,5 = la mitad).", 0, 1, 0.05),
    _c("regrueso_alto_m", "measurements.regrueso_alto_m", "mesada", "Material por metro de regrueso (m)", "metros", 0.05, "Si el regrueso viene sin piezas en el despiece, se suman metros × este valor al material. Estándar = 5cm", 0.01, 0.2, 0.01),
    _c("dos_tramos_desde_m", "measurements.dos_tramos_desde_m", "mesada", "Largo desde el que dice «2 tramos» (m)", "metros", 3, "Las mesadas de este largo o más llevan la leyenda «SE REALIZA EN 2 TRAMOS» (no en edificios).", 1.5, 6, 0.1),
    _c("discount_operador_min_pct", "discount.operador_min_pct", "descuentos", "Descuento del operador: mínimo %", "numero", 1, "Un descuento escrito en el pedido por debajo de este % se descarta.", 0, 99, 1),
    _c("discount_operador_max_pct", "discount.operador_max_pct", "descuentos", "Descuento del operador: máximo %", "numero", 50, "Un descuento escrito en el pedido por encima de este % se descarta y se avisa.", 1, 99, 1),
    _c("edificio_flete_mesadas_per_trip", "building.flete_mesadas_per_trip", "edificios", "Edificio: mesadas por viaje de flete", "numero", 6, "En obras de edificio se cobra un flete cada tantas piezas (redondeando para arriba).", 1, 50, 1),
    _c("materiales_sinteticos", "materials.sinteticos", "materiales", "Materiales sintéticos (llevan merma)", "lista", ["silestone", "dekton", "neolith", "puraprima", "purastone", "laminatto"], "Familias separadas por coma. Solo estas tienen merma; la piedra natural (granito, mármol) nunca."),
    _c("materiales_sinterizados", "materials.sinterizados", "materiales", "Materiales sinterizados (SKU propios de mano de obra)", "lista", ["dekton", "neolith", "puraprima", "laminatto"], "Familias separadas por coma. Usan sus propios SKU de pegado, anafe, colocación, faldón y tomas."),
    _c("materiales_merma_media_placa", "materials.merma_media_placa", "materiales", "Merma contra media placa", "lista", ["silestone"], "El desperdicio se calcula contra media placa."),
    _c("materiales_merma_placa_entera", "materials.merma_placa_entera", "materiales", "Merma contra placa entera", "lista", ["purastone", "puraprima", "dekton", "neolith", "laminatto"], "El desperdicio se calcula contra placa entera."),
    _c("placa_estandar_m2", "plate_sizes.estandar.m2", "materiales", "Placa estándar (m²)", "numero", 4.2, "Silestone y Purastone. Un material nuevo que no figure en el mapa de placas usa 4,2 m².", 1, 20, 0.01),
    _c("placa_especial_m2", "plate_sizes.especial.m2", "materiales", "Placa especial (m²)", "numero", 5.12, "Dekton, Neolith, Puraprima y Laminatto.", 1, 20, 0.01),
    _c("iva_percentage", "iva.percentage", "costing", "IVA (%)", "porcentaje", 21, "Se aplica a todos los catálogos (que vienen sin IVA). Al guardar se actualiza solo el multiplicador (1 + IVA/100).", 0, 50, 0.5),
    _c("plazo_default_dias", "delivery_days.default", "operativos", "Plazo de entrega por defecto (días)", "numero", 30, "Desde la toma de medidas. Al guardar se actualiza solo el texto del plazo. Si el pedido escribe otro plazo, ese manda.", 1, 365, 1),
    _c("plazo_por_m2", "delivery_days.range_enabled", "operativos", "Plazo según m² del pedido", "si_no", false, "Activada: el plazo por defecto se reemplaza por el de los tramos de abajo."),
    _c("plazo_tramo1_hasta_m2", "delivery_days.tiers.0.max_m2", "operativos", "Plazo por m²: primer tramo, hasta (m²)", "metros", 3, "Pedidos de hasta estos m² usan los días del primer tramo. Tiene que ser menor que el segundo.", 0.5, 500, 0.5),
    _c("plazo_tramo1_dias", "delivery_days.tiers.0.days", "operativos", "Plazo por m²: primer tramo (días)", "numero", 20, "Se actualiza solo el texto del plazo.", 1, 365, 1),
    _c("plazo_tramo2_hasta_m2", "delivery_days.tiers.1.max_m2", "operativos", "Plazo por m²: segundo tramo, hasta (m²)", "metros", 6, "Pedidos de más que el primer tramo y hasta estos m².", 0.5, 500, 0.5),
    _c("plazo_tramo2_dias", "delivery_days.tiers.1.days", "operativos", "Plazo por m²: segundo tramo (días)", "numero", 30, "Se actualiza solo el texto del plazo.", 1, 365, 1),
    _c("plazo_tramo3_dias", "delivery_days.tiers.2.days", "operativos", "Plazo por m²: pedidos más grandes (días)", "numero", 40, "Para lo que pasa del segundo tramo. Se actualiza solo el texto del plazo.", 1, 365, 1),
    _c("flete_frases_sin_flete", "flete_frases.sin_flete", "operativos", "Frases que sacan el flete", "lista", ["sin flete", "no necesita flete", "sin el flete", "sacar flete", "quitar flete", "remover flete", "eliminar flete", "sacar el flete", "quitar el flete", "ya no lleva flete"], "Una frase por coma. Si el pedido la dice, el presupuesto va sin flete. Ej.: «sin flete», «sacar el flete»."),
    _c("flete_frases_retira_cliente", "flete_frases.retira_cliente", "operativos", "Frases de «el cliente retira»", "lista", ["lo retiro", "retiro yo", "voy a buscar", "lo busco", "retira en fábrica", "retira en fabrica", "retiro en fábrica", "retiro en fabrica", "retiro en taller", "retiro en el taller", "retiro en la fábrica", "retiro en la fabrica", "retiro en marmolería", "retiro en marmoleria"], "Sacan el flete solo si el pedido no pide flete en otra parte. Ej.: «lo retiro», «retira en fábrica». Un «retiro» de la mesada vieja no cuenta."),
    _c("ctx_anafe_obligatorio", "contexto.campos.anafe.obligatorio", "paso2", "Anafe: obligatorio", "si_no", true, "Activado: el Paso 2 no deja seguir sin decir si lleva anafe. Desactivado: queda como dato opcional."),
    _c("ctx_pileta_obligatorio", "contexto.campos.pileta.obligatorio", "paso2", "Pileta: obligatoria", "si_no", true, "Activado: el Paso 2 no deja seguir sin indicar la pileta (o que no lleva)."),
    _c("ctx_zocalo_obligatorio", "contexto.campos.zocalo.obligatorio", "paso2", "Zócalo: obligatorio", "si_no", true, "Activado: el Paso 2 no deja seguir sin indicar el zócalo (o que no lleva). Cliente, obra, material y localidad siempre son obligatorios."),
    _c("ctx_por_ambiente_desde", "contexto.por_ambiente_desde", "paso2", "Preguntar por ambiente desde (ambientes)", "numero", 2, "Con esta cantidad de ambientes o más, pileta, zócalo y anafe se preguntan ambiente por ambiente.", 2, 10, 1),
    _c("ctx_pileta_qty_max", "contexto.pileta_qty_max", "paso2", "Piletas por ambiente: máximo", "numero", 4, "Tope de piletas que se acepta en un mismo ambiente.", 1, 10, 1),
    _c("ctx_zocalo_excluye_piezas", "contexto.zocalo_excluye_piezas", "paso2", "Piezas que no llevan zócalo", "lista", ["isla", "pata"], "Palabras separadas por coma. Una pieza que las nombra se saltea al preguntar el zócalo."),
    _c("ctx_bloqueo_activo", "contexto.bloqueo_activo", "paso2", "Bloquear el chat si faltan datos", "si_no", false, "Activado: el chat también rechaza confirmar el contexto si falta algún dato obligatorio. Desactivado: solo lo avisa el formulario."),
    _c("amb_cocina_sinonimos", "contexto.ambientes.cocina.sinonimos", "paso2", "Cocina: palabras con las que se reconoce", "lista", ["cocina", "isla", "barra", "desayunador"], "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «cocina»."),
    _c("amb_cocina_servicios", "contexto.ambientes.cocina.servicios", "paso2", "Cocina: qué se pregunta", "lista", ["pileta", "zocalo", "anafe"], "Se pregunta por cada cocina: pileta, zocalo y/o anafe."),
    _c("amb_bano_sinonimos", "contexto.ambientes.bano.sinonimos", "paso2", "Baño: palabras con las que se reconoce", "lista", ["baño", "bano", "vanitory", "toilette", "toilet"], "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «baño»."),
    _c("amb_bano_servicios", "contexto.ambientes.bano.servicios", "paso2", "Baño: qué se pregunta", "lista", ["pileta", "zocalo"], "Se pregunta por cada baño: pileta, zocalo y/o anafe."),
    _c("amb_lavadero_sinonimos", "contexto.ambientes.lavadero.sinonimos", "paso2", "Lavadero: palabras con las que se reconoce", "lista", ["lavadero"], "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «lavadero»."),
    _c("amb_lavadero_servicios", "contexto.ambientes.lavadero.servicios", "paso2", "Lavadero: qué se pregunta", "lista", ["pileta", "zocalo"], "Se pregunta por cada lavadero: pileta, zocalo y/o anafe."),
    _c("amb_quincho_sinonimos", "contexto.ambientes.quincho.sinonimos", "paso2", "Quincho: palabras con las que se reconoce", "lista", ["quincho", "parrilla", "asador"], "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «quincho»."),
    _c("amb_quincho_servicios", "contexto.ambientes.quincho.servicios", "paso2", "Quincho: qué se pregunta", "lista", ["pileta", "zocalo", "anafe"], "Se pregunta por cada quincho: pileta, zocalo y/o anafe."),
    _c("amb_isla_sinonimos", "ambientes_extra.isla.sinonimos", "paso2", "Isla: palabras con las que se reconoce", "lista", ["isla"], "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «isla»."),
    _c("amb_isla_servicios", "ambientes_extra.isla.servicios", "paso2", "Isla: qué se pregunta", "lista", ["pileta", "anafe"], "Se pregunta por cada isla: pileta, zocalo y/o anafe."),
    _c("sku_pegadopileta", "labor_skus.pegadopileta.normal", "mano_de_obra", "Agujero y pegado de pileta (común)", "texto", "PEGADOPILETA", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_pegadopileta_sint", "labor_skus.pegadopileta.sinterizado", "mano_de_obra", "Agujero y pegado de pileta (sinterizado)", "texto", "PILETADEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_pileta_apoyo", "labor_skus.pileta_apoyo.normal", "mano_de_obra", "Agujero de pileta de apoyo (común)", "texto", "AGUJEROAPOYO", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_pileta_apoyo_sint", "labor_skus.pileta_apoyo.sinterizado", "mano_de_obra", "Agujero de pileta de apoyo (sinterizado)", "texto", "PILETAAPOYODEKTON/NEO", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_pileta_integrada_recta", "labor_skus.pileta_integrada_recta.normal", "mano_de_obra", "Pileta integrada recta (común)", "texto", "PILETAINTEGRADARECTA", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_pileta_integrada_recta_sint", "labor_skus.pileta_integrada_recta.sinterizado", "mano_de_obra", "Pileta integrada recta (sinterizado)", "texto", "PILRECTA DEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_pileta_integrada_a45", "labor_skus.pileta_integrada_a45.normal", "mano_de_obra", "Pileta integrada a 45 (común)", "texto", "PILETAINTEGRADA A 45", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_pileta_integrada_a45_sint", "labor_skus.pileta_integrada_a45.sinterizado", "mano_de_obra", "Pileta integrada a 45 (sinterizado)", "texto", "PILETA45 DEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_pileta_integrada_desague_oculto", "labor_skus.pileta_integrada_desague_oculto.normal", "mano_de_obra", "Pileta integrada desagüe oculto (común)", "texto", "PILETADESAGUEOCULTO", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_pileta_integrada_desague_oculto_sint", "labor_skus.pileta_integrada_desague_oculto.sinterizado", "mano_de_obra", "Pileta integrada desagüe oculto (sinterizado)", "texto", "PILDESAOCULTODEKTON/NEO", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("pileta_integrada_variante", "pileta_integrada.variante_por_defecto", "mano_de_obra", "Pileta integrada: variante si no se nombra otra", "texto", "recta", "recta, a45 o desague_oculto. Es la que se cobra cuando ni el plano ni el operador dicen cuál."),
    _c("sku_anafe", "labor_skus.anafe.normal", "mano_de_obra", "Agujero de anafe (común)", "texto", "ANAFE", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_anafe_sint", "labor_skus.anafe.sinterizado", "mano_de_obra", "Agujero de anafe (sinterizado)", "texto", "ANAFEDEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_colocacion", "labor_skus.colocacion.normal", "mano_de_obra", "Colocación (común)", "texto", "COLOCACION", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_colocacion_sint", "labor_skus.colocacion.sinterizado", "mano_de_obra", "Colocación (sinterizado)", "texto", "COLOCACIONDEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_faldon", "labor_skus.faldon.normal", "mano_de_obra", "Faldón / frentín (común)", "texto", "FALDON", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_faldon_sint", "labor_skus.faldon.sinterizado", "mano_de_obra", "Faldón / frentín (sinterizado)", "texto", "FALDONDEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_corte45", "labor_skus.corte45.normal", "mano_de_obra", "Corte a 45° (común)", "texto", "CORTE45", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_corte45_sint", "labor_skus.corte45.sinterizado", "mano_de_obra", "Corte a 45° (sinterizado)", "texto", "CORTE45DEKTON/NEOLITH", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_tomas", "labor_skus.tomas.normal", "mano_de_obra", "Agujeros de tomas (común)", "texto", "TOMAS", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_tomas_sint", "labor_skus.tomas.sinterizado", "mano_de_obra", "Agujeros de tomas (sinterizado)", "texto", "TOMASDEKTON/NEO", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_pulido", "labor_skus.pulido.normal", "mano_de_obra", "Pulido de cantos (común)", "texto", "PUL", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_pulido_sint", "labor_skus.pulido.sinterizado", "mano_de_obra", "Pulido de cantos (sinterizado)", "texto", "PUL2", "El que se usa con Dekton, Neolith, Puraprima y Laminatto."),
    _c("sku_regrueso", "labor_skus.regrueso.normal", "mano_de_obra", "Regrueso", "texto", "REGRUESO", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("sku_buna", "labor_skus.buna.normal", "mano_de_obra", "Buña", "texto", "MOLBUÑA", "Código de labor.json. Tiene que existir en el catálogo de mano de obra."),
    _c("ia_opus_planos", "ai_engine.use_opus_for_plans", "avanzado", "Leer los planos con el modelo más potente", "si_no", true, "Activado: la lectura de planos de dibujo usa Opus (más preciso, más caro). Desactivado: usa el modelo de siempre."),
    _c("ia_opus_despues_despiece", "ai_engine.use_opus_after_despiece", "avanzado", "Opus también con el despiece ya confirmado", "si_no", true, "Activado: sigue usando Opus aunque el despiece ya esté confirmado. Desactivado: ahorra, las medidas ya llegan como texto."),
    _c("ia_lectura_doble", "ai_engine.dual_read_enabled", "avanzado", "Lectura doble del plano", "si_no", true, "Activado: el plano se lee dos veces y se comparan los resultados."),
    _c("ia_multi_crop", "ai_engine.multi_crop_enabled", "avanzado", "Lectura por recortes", "si_no", true, "Activado: además se lee cada mesada recortada del plano."),
    _c("ia_rotar_planos", "ai_engine.rotate_plan_images", "avanzado", "Girar las imágenes de los planos", "si_no", false, "Activado: prueba rotaciones de la imagen del plano antes de leerla."),
    _c("ia_dpi_planos", "ai_engine.plan_rasterization_dpi", "avanzado", "Calidad de la imagen del plano (DPI)", "numero", 300, "Más alto lee mejor los números chicos pero tarda más y cuesta más.", 100, 400, 1),
    _c("ia_max_ejemplos", "ai_engine.max_examples", "avanzado", "Ejemplos validados que se le muestran a la IA", "numero", 1, "Cuántos presupuestos de ejemplo se agregan al pedido (más ejemplos = más caro).", 0, 5, 1),
    _c("ia_reglas_taller", "ai_engine.taller_rules_mode", "avanzado", "Reglas del taller para zócalos y alzadas", "texto", "off", "off = apagado (como siempre) · shadow = solo calcula y registra qué cambiaría · enforce = lo aplica. Se prende primero en shadow."),
    _c("ia_negacion_operador", "ai_engine.operator_negation_mode", "avanzado", "Respetar «sin pileta» que escribe el operador", "texto", "off", "off = apagado (como siempre) · shadow = solo registra · enforce = una pileta negada por el operador no se agrega sola."),
    _c("localidad_por_defecto", "defaults.localidad_por_defecto", "operativos", "Localidad por defecto", "texto", "rosario", "Se completa sola en un pedido que no dice la localidad (se ve marcada «por defecto») y es la zona de flete de respaldo. Tiene que ser una de las localidades cargadas."),
    _c("empresa_nombre", "company.name", "pdf", "Empresa: nombre", "texto", "D'ANGELO", ""),
    _c("empresa_subtitulo", "company.subtitle", "pdf", "Empresa: subtítulo", "texto", "MARMOLERIA", ""),
    _c("empresa_direccion", "company.address", "pdf", "Empresa: dirección", "texto", "SAN NICOLAS 1160", ""),
    _c("empresa_telefono", "company.phone", "pdf", "Empresa: teléfono", "texto", "341-3082996", ""),
    _c("empresa_email", "company.email", "pdf", "Empresa: email", "texto", "marmoleriadangelo@gmail.com", ""),
    _c("condiciones_generales", "conditions.general", "pdf", "Condiciones generales", "texto_largo", "*PRESUPUESTO SUJETO A VARIACION DE PRECIO\n*MATERIALES IMPORTADOS SEGUN COTIZACION DOLAR VENTA BANCO NACION AL MOMENTO DE LA CONFIRMACION\n*LA TOMA DE MEDIDAS NO PODRA SUPERAR LOS 30 DIAS DESDE LA CONFIRMACION, CASO CONTRARIO EL 20% RESTANTE SE ACTUALIZARA SEGUN INDICE LA CONSTRUCCION\n*PRESUPUESTO DEFINITIVO SEGUN MEDIDAS TOMADAS EN OBRA\n*LOS PRECIOS INCLUYEN IVA", "Sale al pie del presupuesto. Una condición por línea (empezá cada una con *)."),
    _c("condiciones_pago", "conditions.payment", "pdf", "Formas de pago", "texto_largo", "*Materiales Importados: 80% seña, 20% restante contra entrega (cotizacion dolar venta BCO NACION).\n*Materiales Nacionales: 80% seña, 20% restante contra entrega.\nPago contado / transferencia / debito / credito / cheques 15 dias para importados y 30 dias para nacionales\nTARJETAS DE CREDITO CONSULTAR PLANES", "Sale al pie del presupuesto. Una condición por línea."),
    _c("edificio_cond_titulo", "condiciones_edificio.title", "pdf", "Condiciones de edificio: título", "texto", "CONDICIONES CONTRATACIÓN MARMOLERIA", ""),
    _c("edificio_cond_encabezado", "condiciones_edificio.header_line", "pdf", "Condiciones de edificio: encabezado", "texto", "Cliente: {cliente} - {obra} - {fecha}", "Podés usar {cliente}, {obra} y {fecha}."),
    _c("edificio_cond_items", "condiciones_edificio.items", "pdf", "Condiciones de edificio: ítems", "lineas", ["El presupuesto enviado es estimativo según medidas de planos. El presupuesto definitivo se ajustará según medidas relevadas en obra.", "Plazo de entrega estimado {plazo}. Se realizan entregas parciales cada 15/20 días por certificación.", "Por ser el granito un material de la naturaleza las partidas pueden venir con vetas, tonalidades o variaciones propias del material.", "En cada una de las entregas se deberá firmar un remito con detalle de dicha entrega. Este será controlado por parte del cliente y una vez firmado conformidad no se aceptarán reclamos de piezas faltantes o rotura de material.", "Condiciones de pago material y mano de obra: El presupuesto se seña con el 80% de acopio, pago contado o cheques 0-15-30. El 20% contra certificación de entrega 0-15-30.", "Material presupuestado calidad EXTRA - 20MM ESPESOR.", "LAS MESADAS SE DEJAN EN PIE DE OBRA.", "NO INCLUYE COLOCACIÓN DE MESADAS.", "NO INCLUYE PILETAS."], "Un ítem por línea. Podés usar {cliente}, {obra}, {fecha} y {plazo}."),
    _c("edificio_cond_plazo", "condiciones_edificio.default_plazo", "pdf", "Condiciones de edificio: plazo por defecto", "texto", "60 DIAS HÁBILES DESDE LA TOMA DE MEDIDAS EN OBRA", "Es lo que reemplaza a {plazo} cuando el pedido no escribe uno."),
    _c("edificio_divisor_mano_de_obra", "building.divisor_mano_de_obra", "edificios", "Edificio: divisor de mano de obra", "numero", 1.05, "La mano de obra de edificios (menos el flete) se divide por este número. 1 = sin descuento.", 1, 1.5, 0.01),
  ],
};

let _camposStore: ConfigCampos = structuredClone(_camposDefaults);

export async function getConfigCampos(): Promise<ConfigCampos> {
  return structuredClone(_camposStore);
}

export async function saveConfigCampos(
  cambios: Record<string, ConfigValor>,
): Promise<{ ok: boolean; guardados: string[] }> {
  for (const c of _camposStore.campos) if (c.ruta in cambios) c.valor = cambios[c.ruta];
  return { ok: true, guardados: Object.keys(cambios).sort() };
}

const _amb = (ambiente: string, etiqueta: string, n: number, mn: number, mx: number, extra: Partial<VigiaCalibracion["ambientes"][number]>) => ({
  ambiente, etiqueta, n, p2: null, p50: null, p98: null, maximo: null,
  rango_actual: { m2_min: mn, m2_max: mx }, rango_sugerido: null, pct_con_aviso_hoy: null, pocos_datos: n < 30, ...extra,
});

/** Mock de GET /api/admin/vigia/calibracion: una cocina con datos, un baño con pocos y el resto vacío. */
export async function getVigiaCalibracion(meses = 12): Promise<VigiaCalibracion> {
  return {
    meses, presupuestos: 47, minimo: 30, meta_pct_con_aviso: 5,
    ambientes: [
      _amb("cocina", "Cocina", 41, 1.5, 8, { p2: 2.08, p50: 3.9, p98: 6.92, maximo: 7.4, rango_sugerido: { m2_min: 2.1, m2_max: 6.9 }, pct_con_aviso_hoy: 2.4, pocos_datos: false }),
      _amb("bano", "Baño", 12, 0.2, 2.5, { p2: 0.4, p50: 0.9, p98: 1.9, maximo: 2.1, pct_con_aviso_hoy: 0 }),
      _amb("lavadero", "Lavadero", 0, 0.3, 2.5, {}),
      _amb("quincho", "Quincho", 0, 0.5, 6, {}),
      _amb("isla", "Isla", 3, 0.8, 4, { p2: 1.2, p50: 1.6, p98: 2.2, maximo: 2.2, pct_con_aviso_hoy: 0 }),
    ],
  };
}

/** Mock de GET /api/admin/ia-metricas: 3 meses con datos, todavía sin veredicto a favor. */
export async function getIaMetricas(meses = 6): Promise<IaMetricas> {
  const mes = (m: string, casos: number, acum: number, pct: number | null, valido: boolean, extra: Partial<IaMetricas["meses"][number]> = {}) => ({
    mes: m, casos, casos_acumulados: acum, tramos_ia: casos * 8, corregidas: casos, inventadas: 2, faltantes: 1, tramos_corregidos: Math.round((casos * 8 * (pct ?? 0)) / 100),
    pct_corregido: pct, mes_valido: valido, motivos: {}, costo_ia_usd: 0, costo_por_origen: {}, costo_lectura_plano_usd: 0,
    costo_mediana_por_presupuesto_usd: null, mediana_minutos_hasta_pdf: null, alertas_vigia_promedio: null, ...extra,
  });
  return {
    meses: [
      mes("2026-10", 12, 12, 31.2, false, { costo_ia_usd: 41.5, costo_lectura_plano_usd: 30.2, costo_mediana_por_presupuesto_usd: 1.8, mediana_minutos_hasta_pdf: 22.5, alertas_vigia_promedio: 0.4 }),
      mes("2026-11", 34, 46, 24.6, true, { costo_ia_usd: 96.3, costo_lectura_plano_usd: 70.1, costo_mediana_por_presupuesto_usd: 1.5, mediana_minutos_hasta_pdf: 18, alertas_vigia_promedio: 0.3 }),
      mes("2026-12", 21, 67, 19.8, true, { costo_ia_usd: 58.9, costo_lectura_plano_usd: 44.7, costo_mediana_por_presupuesto_usd: 1.4, mediana_minutos_hasta_pdf: 15.5, alertas_vigia_promedio: 0.2 }),
    ].slice(-Math.max(1, meses)),
    motivos_total: { medida_mal_leida: 38, pieza_inventada: 14, pieza_faltante: 9 },
    etapas: [
      { etapa: "armar_piezas", llamadas: 70, fallas: {}, segundos_mediana: 14.2, segundos_max: 41, costo_usd: 2.3 },
      { etapa: "transcribir", llamadas: 82, fallas: { tiempo_agotado: 2 }, segundos_mediana: 6.1, segundos_max: 30, costo_usd: 1.1 },
    ],
    costo_por_origen_total: { agente: 150, lectura_plano: 46.7 },
    costo_hosting_mensual_usd: 300,
    casos_verificados: 67,
    umbrales: { casos_minimos: 400, casos_min_por_mes: 20, meses_estancado: 3, mejora_minima_pp: 2, factor_costo: 1.5 },
    veredicto: {
      conviene: false,
      condiciones: [
        { nombre: "Casos verificados", cumplida: false, detalle: "Hay 67 presupuestos verificados y hacen falta 400." },
        { nombre: "La IA dejó de mejorar", cumplida: false, detalle: "Hay 2 mes(es) con al menos 20 casos y hacen falta 3 para saber si la IA sigue mejorando." },
        { nombre: "Leer planos sale caro", cumplida: false, detalle: "Leer planos costó 70,10 USD en 2026-11 y 44,70 USD en 2026-12; tendría que costar 450,00 USD o más (dos meses seguidos)." },
      ],
    },
  };
}

export function _resetCatalogConfigStore(): void {
  _catalogConfigStore = structuredClone(_catalogConfigDefaults);
  _camposStore = structuredClone(_camposDefaults);
}

/* ─── Catálogo · viewer + Dux importer + backups (sub-PR 22.2.b) ──────
   Mocks deterministas para CI/dev (modo mock · sin NEXT_PUBLIC_API_URL).
   Espejan el shape del backend. El importPreview varía por nombre de
   archivo para que los e2e ejerciten el banner iva_warning y el diff. */

import type {
  CatalogBackup,
  CatalogContent,
  CatalogMeta,
  ImportApplyResponse,
  ImportPreview,
  RestoreBackupResponse,
} from "./types";

const _catalogMetaMock: readonly CatalogMeta[] = [
  { name: "materials-silestone", item_count: 24, last_updated: "04/11/2025" },
  { name: "materials-purastone", item_count: 18, last_updated: "08/01/2026" },
  { name: "materials-dekton", item_count: 20, last_updated: "08/09/2025" },
  { name: "materials-neolith", item_count: 15, last_updated: "08/09/2025" },
  { name: "materials-puraprima", item_count: 12, last_updated: "29/09/2025" },
  { name: "materials-laminatto", item_count: 10, last_updated: "02/12/2025" },
  { name: "materials-granito-nacional", item_count: 30, last_updated: "05/02/2026" },
  { name: "materials-granito-importado", item_count: 22, last_updated: "08/09/2025" },
  { name: "materials-marmol", item_count: 16, last_updated: "08/09/2025" },
  { name: "labor", item_count: 8, last_updated: "25/03/2026" },
  { name: "delivery-zones", item_count: 32, last_updated: "15/12/2025" },
  { name: "sinks", item_count: 14, last_updated: "31/10/2025" },
  { name: "architects", item_count: 8, last_updated: null },
  { name: "config", item_count: 1, last_updated: null },
];

export async function listCatalogs(): Promise<CatalogMeta[]> {
  return structuredClone(_catalogMetaMock) as CatalogMeta[];
}

export async function getCatalog(name: string): Promise<CatalogContent> {
  if (name === "config") return structuredClone(_catalogConfigStore);
  // Lista representativa de ítems para el viewer.
  const currency = name === "labor" || name.includes("nacional") ? "ARS" : "USD";
  const field = currency === "ARS" ? "price_ars" : "price_usd";
  return [
    {
      sku: "SKU001",
      name: `${name} · item 1`,
      [field]: 12500,
      currency,
      price_includes_vat: false,
      last_updated: "04/11/2025",
    },
    {
      sku: "SKU002",
      name: `${name} · item 2`,
      [field]: 18900,
      currency,
      price_includes_vat: false,
      last_updated: "04/11/2025",
    },
    {
      sku: "SKU003",
      name: `${name} · item 3`,
      [field]: 9300,
      currency,
      price_includes_vat: false,
      last_updated: "04/11/2025",
    },
  ];
}

const _backupsMock: Record<number, { catalog_name: string } & CatalogBackup> = {
  101: {
    id: 101,
    catalog_name: "materials-silestone",
    created_at: "2026-05-20T14:32:00",
    source_file: "dux_materials_2026-05.xlsx",
    stats: { items_before: 24, updated: 6, new: 2 },
  },
  102: {
    id: 102,
    catalog_name: "materials-silestone",
    created_at: "2026-04-02T09:10:00",
    source_file: "dux_materials_2026-04.xlsx",
    stats: { items_before: 22, updated: 4, new: 0 },
  },
};

export async function listBackups(name: string): Promise<CatalogBackup[]> {
  return Object.values(_backupsMock)
    .filter((b) => b.catalog_name === name)
    .map(({ catalog_name: _c, ...rest }) => structuredClone(rest));
}

export async function restoreBackup(backupId: number): Promise<RestoreBackupResponse> {
  const b = _backupsMock[backupId];
  return {
    ok: true,
    catalog: b?.catalog_name ?? "materials-silestone",
    restored_from_backup: backupId,
  };
}

export async function importPreview(file: File): Promise<ImportPreview> {
  // El nombre del archivo dispara el flag global iva_warning (e2e del banner).
  const ivaWarning = /iva/i.test(file.name);
  return {
    format: "dux_materials",
    total_items: 28,
    iva_warning: ivaWarning,
    currency_mismatch: false,
    warnings: ivaWarning
      ? ["El archivo solo tiene columna de precio CON IVA."]
      : ["SKU 'SIL-999': cambio de precio +42.0% (100 → 142)"],
    catalogs: {
      "materials-silestone": {
        catalog: "materials-silestone",
        currency: "USD",
        file_currency: "USD",
        price_field: "price_usd",
        updated: [
          {
            sku: "SIL-001",
            name: "Silestone Blanco",
            old_price: 120,
            new_price: 135,
            change_pct: 12.5,
          },
          {
            sku: "SIL-999",
            name: "Silestone Negro",
            old_price: 100,
            new_price: 142,
            change_pct: 42.0,
          },
        ],
        normalized: [
          { sku: "SIL-010", name: "Silestone Gris", old_price: 99.999, new_price: 100.0 },
        ],
        new: [{ sku: "SIL-200", name: "Silestone Arena", price: 155 }],
        missing: [{ sku: "SIL-050", name: "Silestone Marfil", price: 110 }],
        zero_price: [{ sku: "SIL-300", name: "Silestone Demo" }],
        unchanged: 19,
        warnings: ["SKU 'SIL-999': cambio de precio +42.0% (100 → 142)"],
        total_in_file: 23,
        total_in_catalog: 24,
      },
      "materials-dekton": {
        catalog: "materials-dekton",
        currency: "USD",
        file_currency: "USD",
        price_field: "price_usd",
        updated: [
          { sku: "DEK-001", name: "Dekton Aura", old_price: 200, new_price: 210, change_pct: 5.0 },
        ],
        normalized: [],
        new: [],
        missing: [],
        zero_price: [],
        unchanged: 19,
        warnings: [],
        total_in_file: 20,
        total_in_catalog: 20,
      },
    },
    unmatched: [{ sku: "XYZ-001", name: "Item sin catálogo", price: 50 }],
  };
}

export async function importApply(input: {
  file: File;
  catalogs: string[];
  includeNew: boolean;
  sourceFile: string;
}): Promise<ImportApplyResponse> {
  const results: ImportApplyResponse["results"] = {};
  for (const cat of input.catalogs) {
    if (cat === "materials-silestone") {
      results[cat] = {
        ok: true,
        updated: 2,
        normalized: 1,
        added: input.includeNew ? 1 : 0,
        skipped_zero: 1,
      };
    } else {
      results[cat] = { ok: true, updated: 1, normalized: 0, added: 0, skipped_zero: 0 };
    }
  }
  return {
    ok: true,
    results,
    source_file: input.sourceFile || input.file.name,
  };
}

export async function getGmailStatus(): Promise<import("./real").GmailStatus> {
  return { configured: false, connected: false, email: null };
}
export async function getGmailConnectUrl(): Promise<string> {
  return "#";
}
export async function disconnectGmail(): Promise<void> {}

export async function listGmailRequests(): Promise<import("./real").GmailRequest[]> {
  return [];
}
export async function syncGmail(): Promise<import("./real").GmailSyncResult> {
  return { revisados: 0, pedidos_nuevos: 0, sin_clasificar: 0, pendientes: 0 };
}
export async function dismissGmailRequest(_id: string): Promise<void> {}

export async function createQuoteFromGmail(_id: string): Promise<string> {
  return "mock-quote";
}

const MOCK_MATERIALES = [
  "SILESTONE BLANCO NORTE",
  "PURASTONE BLANCO PALOMA",
  "GRANITO GRIS MARA",
  "GRANITO NEGRO BRASIL",
  "DEKTON KELYA",
];

/** Mock de las sugerencias: filtra una lista fija por lo que escribió el operador. */
export async function suggestMaterials(q: string): Promise<string[]> {
  const t = q.trim().toLowerCase();
  if (t.length < 2) return [];
  return MOCK_MATERIALES.filter((m) => m.toLowerCase().includes(t));
}

/* ─── Paso 2 por ambiente (vista nueva) · ver mocks-pedido.ts ─── */
export {
  getPedido,
  patchPedido,
  addPedidoMaterial,
  setPedidoMaterial,
  deletePedidoPresupuesto,
  addPedidoMedida,
  confirmarPedido,
  enviarContextoConfirmado,
  _resetPedidoStore,
} from "./mocks-pedido";
