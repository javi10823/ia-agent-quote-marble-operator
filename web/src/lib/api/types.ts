/**
 * Tipos compartidos del client v2 · Sprint 3 api-integration.
 *
 * Hogar único de los tipos que consumen mocks.ts + real.ts + el resto del
 * frontend. Si el backend real devuelve un shape distinto, el adapter vive
 * en real.ts — estos tipos NO cambian (el frontend no se entera del switch).
 */
import type { DashboardQuote, DashboardStatus, DashboardCounts } from "../mocks/dashboardDataset";

export type { DashboardQuote, DashboardStatus, DashboardCounts };

export const V2_API_BASE = "/api";

/* ─── Brief / draft (paso 1) ─────────────────────────────────────── */

export interface CreateDraftQuoteInput {
  /** Sprint 4 paso-1-chips-brief-libre: relajado a opcional. Backend
   * acepta `plan_files=[]` (router.py:2089 default `File([])`). Permite
   * text-only y la ruta "Cargar a mano →" del mockup B sin planFile. */
  planFile: File | null;
  photos?: File[];
  briefText?: string;
  /** Chips opcionales del paso-1-A/B · si vienen poblados, se prependen
   * al `message` enviado al backend como prefix estructurado. */
  cliente?: string;
  ambiente?: string;
  plazo?: string;
}

export interface CreateDraftQuoteResponse {
  id: string;
  status: "draft";
  createdAt: string;
}

export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Un dato del contexto que falta o es inválido (lo informa POST /context/confirm con 422). */
export interface ContextFaltante {
  code: string;
  campo: string;
  etiqueta: string;
  mensaje: string;
  /** Ambiente al que se refiere (pileta/zócalo/anafe de ese ambiente). */
  ambiente?: string;
  /** Los más parecidos entre los que elegir (material ambiguo). */
  opciones?: string[];
}

/** El backend no deja confirmar el Paso 2: faltan datos obligatorios. */
export class ContextIncompleteError extends Error {
  constructor(public faltantes: ContextFaltante[]) {
    super(faltantes.map((f) => f.mensaje).join(" · ") || "Faltan datos del contexto");
    this.name = "ContextIncompleteError";
  }
}

/** Datos que el formulario manda al confirmar (solo los que tienen valor). */
export interface ContextConfirmInput {
  client_name?: string;
  project?: string;
  material?: string;
  localidad?: string;
  anafe?: boolean;
  pileta?: string;
  zocalo?: string;
  plazo?: string;
  tipo_obra?: "particular" | "edificio";
  ambientes?: AmbienteRespuestaInput[];
  /** Otros materiales para las mismas piezas: cada uno genera su propio presupuesto. */
  materiales_extra?: string[];
}

/** Validaciones declarativas (defensa en profundidad — la UI también valida). */
export const VALIDATION = {
  /** Sprint 4 paso-1-chips-brief-libre · 10 MB LITERAL del mockup oficial
   * (dz-sub "PDF · máx. 10 MB · podés sumar hasta 5 fotos..."). Backend
   * Railway tiene MAX_FILE_SIZE=10MB (router.py validation loop). Alinear
   * defensa-en-profundidad. */
  PLAN_MAX_BYTES: 10 * 1024 * 1024, // 10 MB
  PLAN_MIME: ["application/pdf", "image/jpeg", "image/png", "image/webp"] as const,
  PHOTO_MAX_BYTES: 5 * 1024 * 1024, // 5 MB
  PHOTO_MIME: ["image/jpeg", "image/png"] as const,
  PHOTOS_MAX_COUNT: 5,
  BRIEF_MAX_CHARS: 2000,
} as const;

/* ─── Contexto (paso 2) ──────────────────────────────────────────── */

export type ContextOrigin = "BRIEF" | "INFERIDO" | "DEFAULT" | "EDITADO" | "FALTA";

export interface ContextField<T = string | number | boolean | null> {
  value: T;
  origin: ContextOrigin;
  edited?: boolean;
  /** Valores posibles para elegir (ej: los materiales más parecidos). */
  opciones?: string[];
}

export interface ContextData {
  cliente: string | null;
  project: string | null;
  contacto: string | null;
  localidad: string | null;
  plazo: string | null;
  tipologia: string | null;
  tipo_obra: "particular" | "edificio";
  material: string | null;
  pileta: string | null;
  zocalo: string | null;
  regrueso: string | null;
  anafe: boolean;
}

/** Un ambiente del pedido (cocina, baño…) con lo que se le pregunta y lo que ya se contestó. */
export interface AmbienteContexto {
  clave: string;
  etiqueta: string;
  /** Qué servicios se preguntan en este ambiente (viene de la config del backend). */
  servicios: Array<"pileta" | "zocalo" | "anafe">;
  piezas: string[];
  respuestas: { pileta?: string; zocalo?: string; anafe?: boolean };
}

export type ContextResponse = {
  [K in keyof ContextData]: ContextField<ContextData[K]>;
} & {
  /** Con 2 o más ambientes, pileta/zócalo (y anafe) se contestan por ambiente; vacío si es uno solo. */
  ambientes?: AmbienteContexto[];
};

/** Lo que contestó el operador para un ambiente, tal como lo recibe el backend. */
export interface AmbienteRespuestaInput {
  clave: string;
  pileta?: string;
  zocalo?: string;
  anafe?: boolean;
}

/* ─── Chat scoped (SSE) ──────────────────────────────────────────── */

export type ChatScope = "contexto" | "despiece" | "calculo" | "pdf";

/**
 * Chunk del stream del chat. El backend real (router.py:2355-2380) emite 7
 * tipos. `text` se concatena; `action` es status transitorio; los 3 tipos de
 * card (`context_analysis`, `dual_read_result`, `zone_selector`) traen su
 * payload como **JSON string dentro de `content`** (doble parse → parseSSEContent).
 * `done` cierra el stream; `error` reporta.
 */
export interface ChatStreamChunk {
  type:
    | "text"
    | "action"
    | "context_analysis"
    | "dual_read_result"
    | "zone_selector"
    | "done"
    | "error";
  content?: string;
  /** Código del corte (rate_limit, overloaded, usage_limit, api_error) en `error`. */
  code?: string;
  /** sólo en `error` del mock legacy. */
  message?: string;
  /** `done` con `error: true` en el error-path del backend. */
  error?: boolean;
}

/** Parsea `content` cuando el event type lo trae como JSON string (card events). */
export function parseSSEContent<T = unknown>(chunk: ChatStreamChunk): T | string {
  if (!chunk.content) return "";
  try {
    return JSON.parse(chunk.content) as T;
  } catch {
    return chunk.content;
  }
}

/* ─── Dashboard ──────────────────────────────────────────────────── */

export interface ListQuotesFilters {
  statuses?: ReadonlyArray<DashboardStatus>;
  search?: string;
  kpi?: "expire-soon" | "no-response";
}

export interface DashboardKpis {
  expireSoon: number;
  noResponse: number;
  pendingAction: number;
  counts: DashboardCounts;
}

/* ─── Quote header (chrome shell) ────────────────────────────────── */

export interface QuoteHeader {
  id: string;
  client: string;
  clientFull: string;
  material: string;
  /** Número (mock) o "—" degradado en modo real (cast en real.ts cuando el
   *  backend no expone m². El componente lo renderiza vía toLocaleString que
   *  en un string devuelve el string tal cual → "— m²"). */
  m2: number;
  status: DashboardStatus;
  /** Cliente y obra tal cual están guardados ("" si faltan). Sin definir en mocks.
   *  Los usa el despiece para pedirlos antes de calcular (son obligatorios). */
  clientName?: string;
  project?: string;
}

/* ─── Piezas / despiece (paso 3) ─────────────────────────────────── */

export interface DetectedSymbol {
  src: string;
  out: string;
}

export type PieceType = "encimera" | "frente" | "zocalo" | "alzada" | "isla" | (string & {});

export interface PieceOptions {
  pileta?: { tipo: "empotrada" | "sobre-mesada" | null; sku?: string };
  anafe?: boolean;
  tomas?: number;
  alzada?: boolean;
  regrueso_mm?: number;
}

export interface Piece {
  id: string;
  type: PieceType;
  label: string;
  sublabel?: string;
  width_mm: number;
  depth_mm: number;
  quantity: number;
  options: PieceOptions;
  detected_symbols?: DetectedSymbol[];
  origin: "IA" | "EDITADO" | "AGREGADO_MANUAL";
  confidence?: number;
  extracted_from?: string;
  edited?: boolean;
  /** La medida no tiene respaldo en el plano: el operador debe verificarla. */
  needs_review?: boolean;
  review_reason?: string | null;
  /** Sector del despiece. Con más de uno, la tabla se muestra en secciones. */
  ambiente?: string | null;
  ambiente_etiqueta?: string | null;
}

export interface TimelineStep {
  step: 1 | 2 | 3 | 4;
  label: string;
  state: "pending" | "running" | "done" | "failed";
  detail?: string;
  started_at?: string;
  completed_at?: string;
}

/** Resumen del despiece que arma el backend (`despiece_summary.py`). */
export interface DespieceSummaryGap {
  /** "faltan" (bloquea) o "medidas" (hay que confirmarlas): una línea por tipo, ya agrupadas. */
  kind: string;
  piece_ids: string[];
  /** Ej.: "3 medidas por confirmar". */
  reason: string;
  /** Texto técnico, para mostrar colapsado. */
  detail: string[];
  severity: "bloqueante" | "revisar";
}

export interface DespieceSummary {
  detected: {
    sectores: number;
    mesadas: number;
    m2: number;
    zocalo_ml: number;
    alzada_ml: number;
    faldones: number;
    faldon_ml: number;
  };
  gaps: DespieceSummaryGap[];
  questions: Array<{
    id: string;
    label: string;
    question: string;
    options: Array<{ value: string; label: string }>;
    recommended: string | null;
    detail_placeholder?: string | null;
  }>;
  questions_hidden?: number;
  /** Lo que se asumió con la regla del taller, en texto corto ("sin frentín"). */
  assumed?: string[];
  /** Notas libres que dejó el operador para el taller. */
  notes?: string[];
  /** Datos del Paso 2 que faltan (presupuestos viejos): el panel avisa y lleva a completarlos. */
  contexto_incompleto?: ContextFaltante[];
  status: {
    level: "listo" | "revisar" | "bloqueado";
    bloqueantes: number;
    a_revisar: number;
    preguntas: number;
    pendientes?: number;
    next_action: string;
  };
}

/** Aviso del vigía: una medida que se ve rara. `severidad: "info"` solo informa; `"confirmar"` bloquea la emisión
 * hasta que el operador confirma esa medida (`clave` identifica esa anomalía: si la medida cambia, cambia la clave). */
export interface VigiaAlerta {
  codigo: "AMBIENTE_M2" | "LARGO_PIEZA" | "PROFUNDIDAD" | "PLACA" | "PRECIO_CATALOGO" | "COBRADO_DISTINTO" | string;
  /** Pieza del despiece a la que apunta (null si es del ambiente entero). */
  pieza_id: string | null;
  ambiente: string | null;
  texto: string;
  valor?: number | number[] | (string | number)[] | null;   // COBRADO_DISTINTO manda [pieza, medida, cuántas, cobrado]
  min?: number | number[] | null;
  max?: number | number[] | null;
  /** Ausente en respuestas viejas y mocks: se trata como "info". */
  severidad?: "info" | "confirmar";
  clave?: string;
  /** True si el operador ya confirmó esta anomalía exacta. */
  confirmada?: boolean;
}

export interface PieceList {
  pieces: Piece[];
  status: "pending" | "inferring" | "done" | "failed";
  timeline: TimelineStep[];
  warnings: string[];
  /** Avisos del vigía (medidas raras). Campo aparte de `warnings`; opcional en mocks y respuestas viejas. */
  alertas?: VigiaAlerta[];
  /** Resumen del despiece (opcional: presupuestos viejos y mocks pueden no traerlo). */
  summary?: DespieceSummary | null;
  /** Sprint 3 error-states (mockup 15) · Marina marcó este despiece como
   * "esto no me sirve". Cuando true, DespieceView renderea banner error +
   * tabla `.discarded` + RecoveryBlock con 3 caminos. Mock-only · disparado
   * por sufijo `-REJECTED` en el quoteId. Sprint 4 wirea recovery paths. */
  rejected?: boolean;
  /** Sprint 3 error-states (mockup 17) · chat tiene un mensaje flagged.
   * Mock-only · disparado por sufijo `-FLAGGED`. Cuando presente, el
   * DespieceChatPanel carga el preset (4 mensajes con el último flagged
   * + sessionInfo + composerPrefill). */
  chatFlagged?: ChatFlaggedPreset;
}

/** Sprint 3 error-states (mockup 17) · preset del chat flagged. */
export interface ChatFlaggedPreset {
  /** Mensajes del stream pre-existente (4 mock). El último es flagged. */
  messages: Array<{
    id: string;
    role: "user" | "valentina";
    content: string;
    timestamp: string;
    /** Solo para el último mensaje de Valentina · marca flagged en el UI. */
    flagged?: boolean;
    /** Etiqueta de timestamp relativo del mockup ("14:23 · hace 30s"). */
    relativeTs?: string;
  }>;
  /** Sesión info del header del chat ("4 mensajes · primer turno hace 8 min"). */
  sessionInfo: string;
  /** Sesión info del banner sobre la tabla ("CHAT ABIERTO SOBRE R5 · HACE 8 MIN"). */
  sessionContext: string;
  /** ID de la pieza referida por el chat (para el .row-chat-ref de la tabla). */
  pieceRefId: string;
  /** Texto pre-cargado del composer (último mensaje user). */
  composerPrefill: string;
}

/** m² unitario (half-up a 2 decimales, igual que calculator.py). */
export function pieceM2Unit(piece: Pick<Piece, "width_mm" | "depth_mm">): number {
  return Math.round(((piece.width_mm * piece.depth_mm) / 1_000_000) * 100) / 100;
}

/** m² total = m² unitario × cantidad (half-up a 2 decimales). */
export function pieceM2Total(piece: Pick<Piece, "width_mm" | "depth_mm" | "quantity">): number {
  return Math.round(pieceM2Unit(piece) * piece.quantity * 100) / 100;
}

/** Suma de m² total de un set de piezas. */
export function piecesTotalM2(pieces: Piece[]): number {
  return Math.round(pieces.reduce((sum, p) => sum + pieceM2Total(p), 0) * 100) / 100;
}

/* ─── Paso 4 · Cálculo ──────────────────────────────────────────── */

export type CalcStatus = "pending" | "ok" | "error";

export type CalcCurrency = "ARS" | "USD";

export type AuditKind = "SOURCE" | "REGLA" | "CALC" | "IVA" | "SUMA";

/** Una entrada del bloque `.aud-trail` per-row (SOURCE/REGLA/CALC). */
export interface AuditEntry {
  kind: AuditKind;
  text: string;
}

/** Fila genérica de tabla MO (cols: SKU / desc / cant / base / iva / total). */
export interface LaborRowData {
  sku: string;
  label: string;
  sub?: string;
  qty: string; // ej "6,50 m²" o "1" o "4,98 ml"
  basePrice: string; // ej "$49.698"
  /** Precio unitario con IVA (el del PDF generado). */
  unitPrice?: string;
  iva: string; // ej "×1,21"
  total: string; // ej "$390.875"
  audit?: AuditEntry[];
}

/** Una fila de la sección "material" (sin tabla MO, formato `.row-line`). */
export interface MaterialRow {
  label: string;
  sub?: string;
  qty: string; // ej "6,50 m²"
  unit: string; // ej "USD 249"
  total: string; // ej "USD 1.619" o "−USD 81"
  variant?: "default" | "discount" | "subtotal";
  audit?: AuditEntry[];
}

/** Estado de la sección merma. */
export type MermaStatus = "na" | "aplica" | "error";

export interface MermaSection {
  status: MermaStatus;
  chipLabel: string; // ej "APLICA" / "N/A — Negro Brasil nunca mermea"
  sub?: string;
  /** Cuando aplica: filas de cálculo (placas + sobrante). */
  rows?: MaterialRow[];
  /** Cuando hay sobrante opcional al cliente. */
  sobranteToggle?: { label: string; defaultChecked: boolean };
  /** Cuando hay stock confirmado en taller. */
  stockToggle?: { label: string; defaultChecked: boolean };
  /** Cuando error (estado B): nombre de la fila huérfana + auto-fix CTA. */
  errorRow?: { label: string; detail: string; fixLabel: string };
}

export interface PiletaSection {
  /** Chip de estado: "N/A — pileta empotrada (la trae el cliente)" o "APLICA". */
  chipLabel: string;
  variant: "na" | "info";
  sub?: string;
}

export interface FleteRow {
  zona: string; // ej "Rosario"
  qty: string; // ej "1 viaje"
  basePrice: string;
  total: string;
  audit?: AuditEntry[];
}

/** Totales bi-currency (ARS = MO + flete; USD = material importado). */
export interface GrandTotals {
  ars: { value: string; meta: string };
  usd: { value: string; meta: string };
  /** En estado B (`has-warn`): ARS muestra error-tone con detalle de la merma fantasma. */
  warnDetail?: string;
}

/** Inputs del operador que se persisten al confirmar (mocks-first → sin persist). */
export interface DatosPdfDefaults {
  plazo: string;
  anticipoPct: string;
  saldo: string;
  envio: string;
  notas: string;
  vigenciaDias: string;
}

/** Ajustes de Valentina mostrados en `.calc-banner > .l2 > .adj-list`. */
export interface ValentinaAdjustment {
  text: string;
}

/** Línea del cálculo que el operador puede corregir a mano (eliminar / precio / cantidad). */
export interface CalcLine {
  key: string; // "material" | "sobrante" | "mo-<n>" | "sink-<n>"
  section: "material" | "sobrante" | "mo" | "flete" | "pileta";
  label: string;
  qty: number;
  qtyUnit: string;
  unitPrice: number;
  total: number;
  currency: "ARS" | "USD";
  edited: boolean;
  deleted: boolean;
  editedFields: Array<"qty" | "price">;
  /** Valor calculado por el sistema, antes de la corrección. */
  original: { qty: number; unitPrice: number; total: number };
}

export interface CalculationResult {
  quoteId: string;
  status: CalcStatus;
  /** Resumen línea 1 del calc-banner: "✓ Calculado · {material} · {m²} · Total ARS $… + USD …". */
  bannerSummary: string;
  /** Ajustes que aplicó Valentina (.adj-list). */
  bannerAdjustments: ValentinaAdjustment[];
  /** Sección 01 · Material — filas (incluye descuento arquitecta) + subtotal. */
  material: { rows: MaterialRow[]; subtotal: string };
  /** Sección 02 · Merma / Sobrante. */
  merma: MermaSection;
  /** Sección 03 · Mano de obra (tabla `.etable.cols-mo`). */
  labor: { rows: LaborRowData[]; subtotal: string };
  /** Sección 04 · Piletas (formato compacto). */
  piletas: PiletaSection;
  /** Sección 05 · Flete. */
  flete: FleteRow;
  /** Totales bi-currency. */
  totals: GrandTotals;
  /** Líneas corregibles a mano (solo con el backend real). */
  lines?: CalcLine[];
  hasEdits?: boolean;
  /** Había correcciones y un recálculo posterior las descartó. */
  editsLost?: boolean;
  /** Avisos del vigía (medidas raras, precio lejos del catálogo). Solo informan; opcional en mocks y respuestas viejas. */
  alertas?: VigiaAlerta[];
  /** Si estado B: detalle del patch-banner (trace + mensaje de Valentina). */
  patchError?: {
    traceId: string;
    msg: string;
  };
  /** Defaults del form datos-pdf. */
  datosPdf: DatosPdfDefaults;
}

/** Toggles UI controlados por CalcToolbar (no afectan el cálculo en este PR).
 * Sprint 3 obs-per-row fix-up #1: `auditOn` removido del state local de useCalculo
 * — ahora vive en `useAuditMode` (TopBar global). El field también se eliminó
 * de esta interfaz porque CalcSection (Material/Merma/Labor/Flete) y LaborRow
 * reciben `auditOn` directo del hook global en CalculoView, no del state de
 * toggles. */
export interface CalcToggles {
  ivaVisible: boolean;
  tipoCliente: "particular" | "edificio";
}

// ─── Sprint 3 observability-per-row · mockup 13 ───
// Banner top global de auditoría · visible cuando body[data-audit="on"].
// Mock-only · backend no expone esta metadata (decisión Javi D).

/** Última llamada al modelo IA — primera columna del audit-tray. */
export interface AuditLastCall {
  model: string;
  scope: string;
  tokensIn: number;
  tokensOut: number;
  latencyMs: number;
}

/** Trazabilidad de la corrida — segunda columna del audit-tray. */
export interface AuditTrace {
  traceId: string;
  promptVersion: string;
  temperature: string;
  cacheHitPct: number;
}

/** Evento en sesión — tercera columna del audit-tray. */
export interface AuditEvent {
  /** Formato HH:MM:SS. */
  timestamp: string;
  /** Dot-notation del evento (ej. "despiece.draft.partial"). */
  name: string;
  /** Detalle opcional. */
  detail?: string;
}

/** Snapshot completo del audit-tray. */
export interface AuditSnapshot {
  lastCall: AuditLastCall;
  trace: AuditTrace;
  events: AuditEvent[];
  /** Fix-up #2: marca el snapshot como sin datos reales (fallback genérico).
   * Cuando es true, AuditTray + IaAuditBanner + ChatAuditNote se ocultan
   * (tray gigante con em-dashes = UX rota). El AUDIT toggle en TopBar y el
   * aud-trail per-row del paso-4 siguen visibles porque tienen datos propios
   * independientes del snapshot. */
  isEmpty?: boolean;
}

// ─── Sprint 4 paso-5-pdf-preview · mockup 18 ─────────────────────────────
// Datos del bloque Trazabilidad plegable del sidebar. Mock-only · Sprint 5
// wirea al backend cuando exponga trace_id + inputs_hash de la corrida real.

/** Trazabilidad del PDF v1 · mostrada en `<details class="trace-block">`. */
export interface PdfTrace {
  traceId: string;
  promptVersion: string;
  inputsHash: string;
  /** Snapshot de los JSON consumidos para el cálculo (ej. "materials.json @ 03.05 · architects.json @ 02.05"). */
  snapshot: string;
}

// ─── Sprint 4 paso-5-c-generado · mockup 20 ────────────────────────────────
// Estado C · "v1 generado y enviado". Mock-only en este sub-PR · wire real al
// endpoint POST /api/quotes/{id}/generate del backend en sprint-4/paso-5-pdf-
// real-wire posterior (requiere paso-1-real para que el quote tenga
// quote_breakdown persistido en DB).

/** Info devuelta por `triggerPdfGeneration` y mostrada en el estado C. */
export interface PdfGeneratedInfo {
  pdfUrl: string;
  excelUrl: string;
  driveUrl: string;
  /** Enlace del PDF en Drive (el que se comparte con el cliente). Vacío si todavía no se subió. */
  drivePdfUrl?: string;
  /** Ruta de carpeta de Drive · ej "/Presupuestos/2026/05-mayo/". */
  driveFolderPath: string;
  pdfSizeKb: number;
  excelSizeKb: number;
  /** ISO timestamp del momento de generación. */
  generatedAtIso: string;
  /** Texto display para el banner: "03.05.2026 18:42". */
  generatedAtDisplay: string;
  /** Usuario que generó (ej "Marina"). */
  generatedBy: string;
  /** Trace_id del audit log · matchea el de getAuditSnapshot cuando aplica. */
  traceId: string;
  /** Drive file id mostrado en el trace-block plegable. */
  driveId: string;
}

// ─── Sprint 4 paso-5-d-revision-v2 · mockup 21 ─────────────────────────────
// Estado D · "Revisión v2 (drawer diff side-by-side)". Mock-only · edición
// v2 visual-only en este sub-PR. Wire real backend en sub-PR posterior
// (paso-5-pdf-real-wire) · inputs editables en (paso-5-v2-editable).

/** Fila de la tabla diff side-by-side del drawer. */
export interface PdfV2DiffRow {
  /** Label del campo (ej "Vigencia", "Subtotal MO"). */
  field: string;
  /** Valor v1 formateado para display. */
  v1Value: string;
  /** Valor v2 formateado para display. Si igual a v1 → row sin clase `.diff`. */
  v2Value: string;
  /** Cuando difiere · explicación breve "↳ era ..." mostrada bajo el valor v2. */
  trace?: string;
  /** Tipo de valor para clases auxiliares (`.dd-val.mono` para números/dates,
   * default sin mono para textos largos como "Datos de envío"). */
  display?: "mono" | "text";
  /** Variante de la row (`.dd-row.money` para subtotales). */
  variant?: "default" | "money";
  /** Para casos vacío→texto · marca el lado v1 como `.dd-val.empty`. */
  v1Empty?: boolean;
}

/** Lista de cambios resumidos del mockup 21 · sección Resumen del drawer y
 * del modal confirmar v2 (`.audit-note.purple` con `.modal-ul.tight`). */
export interface PdfV2ChangeSummary {
  /** Texto liso del cambio · admite markup ligero via `prev` y `outcome`. */
  field: string;
  /** "7 →" (antes) opcional. */
  prev?: string;
  /** "15 días" (después) · highlight visual. */
  outcome: string;
}

/** Datos canon del estado D para un quoteId. Mock-only. */
export interface PdfV2RevisionData {
  /** 6 rows del side-by-side. */
  rows: PdfV2DiffRow[];
  /** Resumen para sección "Resumen" y modal v2. */
  summary: PdfV2ChangeSummary[];
  /** Count de cambios (4 con cambio · 2 sin cambio en el canon). */
  diffCount: number;
  unchangedCount: number;
}

/* ─── Sprint 4 audit-trail-copy · GET /api/quotes/{id}/audit-log ─────── */

export interface AuditLogEventItem {
  created_at: string;
  event_type: string;
  source: string;
  summary: string;
  payload: Record<string, unknown>;
  success: boolean;
  error_message?: string | null;
  elapsed_ms?: number | null;
  turn_index?: number | null;
  request_id?: string | null;
}

export interface AuditLogTokensSummary {
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  cost_usd: number;
  iterations: number;
  models_used: string[];
}

export interface AuditLogToolUsage {
  tool_name: string;
  count: number;
  total_ms: number;
  error_count: number;
}

export interface AuditLogMeta {
  quote_id: string;
  status: string;
  client_name?: string | null;
  project?: string | null;
  material?: string | null;
  total_ars?: number | null;
  total_usd?: number | null;
  created_at: string;
  updated_at: string;
}

export interface AuditLogResponse {
  meta: AuditLogMeta;
  input_message?: string | null;
  plan_files: string[];
  events: AuditLogEventItem[];
  events_total: number;
  events_truncated: boolean;
  chat_duration_ms?: number | null;
  tokens: AuditLogTokensSummary;
  tools_used: AuditLogToolUsage[];
  quote_breakdown?: Record<string, unknown> | null;
  errors: AuditLogEventItem[];
}

/* ─── CatalogConfig · Sprint 4 sub-PR 22.2.a config-ui-page ──────────
   Shape del catálogo `config` (api/catalog/config.json). Frontend
   GET/PUT del blob completo, pero solo edita las 6 keys del scope. */

export interface CatalogConfigMeasurements {
  default_depth: number;
  default_zocalo_height: number;
  default_alzada_height: number;
  default_faldon_height?: number;
  [k: string]: unknown;
}

export interface CatalogConfigDefaults {
  colocacion_particulares: boolean;
  /** Regla "sin pileta": true = el cliente la trae (se cobra el agujero). */
  sin_pileta_cobra_agujero?: boolean;
  forma_pago: string;
  [k: string]: unknown;
}

export interface CatalogConfigDiscount {
  imported_percentage?: number;
  national_percentage?: number;
  building_percentage?: number;
  building_min_m2_threshold?: number;
  min_m2_threshold?: number;
  [k: string]: unknown;
}

export interface CatalogConfigMerma {
  small_piece_threshold_m2?: number;
  [k: string]: unknown;
}

export interface CatalogConfig {
  measurements: CatalogConfigMeasurements;
  defaults: CatalogConfigDefaults;
  discount?: CatalogConfigDiscount;
  merma?: CatalogConfigMerma;
  [k: string]: unknown;
}

/* ─── Campos editables de Configuración (esquema declarativo del backend) ──
   GET/PATCH /api/config/campos · api/app/modules/config_ui/campos.py.
   La pantalla se arma con esto: agregar un campo es una línea en el backend. */

export type ConfigCampoTipo = "metros" | "numero" | "porcentaje" | "texto" | "si_no" | "lista" | "texto_largo" | "lineas";
export type ConfigValor = number | string | boolean | string[];

export interface ConfigSeccion {
  id: string;
  titulo: string;
  abierta: boolean;
}

export interface ConfigCampo {
  /** Clave plana estable (data-testid de la pantalla). */
  id: string;
  /** Ruta con puntos dentro de config.json: es la clave del PATCH. */
  ruta: string;
  seccion: string;
  etiqueta: string;
  tipo: ConfigCampoTipo;
  ayuda: string;
  minimo: number | null;
  maximo: number | null;
  paso: number | null;
  defecto: ConfigValor;
  oculto: boolean;
  valor: ConfigValor;
}

export interface ConfigCampos {
  secciones: ConfigSeccion[];
  campos: ConfigCampo[];
}

/* ─── Calibración del vigía · GET /api/admin/vigia/calibracion ─────────────
   Solo lectura: lo que sugieren los presupuestos buenos. Nada se aplica solo. */
export interface VigiaRangoM2 {
  m2_min: number;
  m2_max: number;
}

export interface VigiaCalibracionAmbiente {
  ambiente: string;
  etiqueta: string;
  n: number;
  p2: number | null;
  p50: number | null;
  p98: number | null;
  maximo: number | null;
  rango_actual: VigiaRangoM2 | null;
  rango_sugerido: VigiaRangoM2 | null;
  /** % de presupuestos buenos que hoy tendrían aviso; null si no hay datos o rango. */
  pct_con_aviso_hoy: number | null;
  pocos_datos: boolean;
}

export interface VigiaCalibracion {
  meses: number;
  presupuestos: number;
  minimo: number;
  meta_pct_con_aviso: number;
  ambientes: VigiaCalibracionAmbiente[];
}

/* ─── Datos de la IA · GET /api/admin/ia-metricas ───────────────────────────
   Solo lectura: métricas por mes y el veredicto «¿conviene un modelo propio?». */
export interface IaMetricasMes {
  mes: string;
  casos: number;
  casos_acumulados: number;
  tramos_ia: number;
  tramos_corregidos: number;
  corregidas: number;
  inventadas: number;
  faltantes: number;
  pct_corregido: number | null;
  mes_valido: boolean;
  motivos: Record<string, number>;
  costo_ia_usd: number;
  costo_por_origen: Record<string, number>;
  costo_lectura_plano_usd: number;
  costo_mediana_por_presupuesto_usd: number | null;
  mediana_minutos_hasta_pdf: number | null;
  alertas_vigia_promedio: number | null;
}

export interface IaMetricasEtapa {
  etapa: string;
  llamadas: number;
  fallas: Record<string, number>;
  segundos_mediana: number | null;
  segundos_max: number | null;
  costo_usd: number;
}

export interface IaMetricasCondicion {
  nombre: string;
  cumplida: boolean;
  detalle: string;
}

export interface IaMetricas {
  meses: IaMetricasMes[];
  motivos_total: Record<string, number>;
  etapas: IaMetricasEtapa[];
  costo_por_origen_total: Record<string, number>;
  costo_hosting_mensual_usd: number;
  casos_verificados: number;
  umbrales: {
    casos_minimos: number;
    casos_min_por_mes: number;
    meses_estancado: number;
    mejora_minima_pp: number;
    factor_costo: number;
  };
  veredicto: { conviene: boolean; condiciones: IaMetricasCondicion[] };
}

/** El backend rechazó el guardado (422): un mensaje por ruta. */
export class ConfigCamposError extends Error {
  errores: Record<string, string>;
  constructor(errores: Record<string, string>) {
    super("Hay campos con valores inválidos");
    this.name = "ConfigCamposError";
    this.errores = errores;
  }
}

/* ─── Catálogo · viewer + Dux importer + backups (sub-PR 22.2.b) ──────
   Shapes espejados 1:1 del backend (api/app/modules/catalog/router.py +
   import_parser.py). El diff `unchanged` es un COUNT (int), no lista. */

/** Metadata por catálogo (GET /api/catalog/). */
export interface CatalogMeta {
  name: string;
  item_count: number;
  last_updated: string | null;
}

/** Contenido crudo de un catálogo (GET /api/catalog/{name}) — lista de
    ítems o blob (config). El viewer lo muestra read-only. */
export type CatalogContent = unknown;

/** Backup de un catálogo (GET /api/catalog/backups/{name}). */
export interface CatalogBackup {
  id: number;
  created_at: string | null;
  source_file: string | null;
  /** stats serializado por el backend — shape libre (items_before, updated, new...). */
  stats: Record<string, unknown> | string | null;
}

/* ── Diff de import (POST /api/catalog/import-preview) ── */

export interface ImportUpdatedItem {
  sku: string;
  name: string;
  old_price: number;
  new_price: number;
  change_pct: number;
}

export interface ImportNormalizedItem {
  sku: string;
  name: string;
  old_price: number;
  new_price: number;
}

export interface ImportNewItem {
  sku: string;
  name: string;
  price: number;
}

export interface ImportMissingItem {
  sku: string;
  name: string;
  price: number;
}

export interface ImportZeroPriceItem {
  sku: string;
  name: string;
}

/** Diff por catálogo dentro del preview. */
export interface CatalogDiff {
  catalog: string;
  currency: string;
  file_currency: string;
  price_field: string;
  updated: ImportUpdatedItem[];
  normalized: ImportNormalizedItem[];
  new: ImportNewItem[];
  missing: ImportMissingItem[];
  zero_price: ImportZeroPriceItem[];
  /** COUNT (no lista) de ítems sin cambios. */
  unchanged: number;
  warnings: string[];
  total_in_file: number;
  total_in_catalog: number;
}

/** Respuesta de POST /api/catalog/import-preview. */
export interface ImportPreview {
  format: string;
  total_items: number;
  catalogs: Record<string, CatalogDiff>;
  unmatched: ImportNewItem[];
  /** Flag GLOBAL — banner único (decisión 22.2.b · backend solo emite global). */
  iva_warning: boolean;
  currency_mismatch: boolean;
  warnings: string[];
}

/** Resultado por catálogo dentro de import-apply. */
export interface ImportApplyResult {
  ok: boolean;
  updated?: number;
  normalized?: number;
  added?: number;
  skipped_zero?: number;
  error?: string;
}

/** Respuesta de POST /api/catalog/import-apply. */
export interface ImportApplyResponse {
  ok: boolean;
  results: Record<string, ImportApplyResult>;
  source_file: string;
}

/** Respuesta de POST /api/catalog/backups/{id}/restore. */
export interface RestoreBackupResponse {
  ok: boolean;
  catalog: string;
  restored_from_backup: number;
}

/* ─── Paso 2 por ambiente · GET /api/quotes/{id}/pedido ───────────────
   Shape crudo del backend (`vista:"nueva"`) y errores propios. El adaptador
   `adapters/pedido-from-api.ts` lo pasa al modelo que usa la pantalla. */
export type PedidoMaterialEstado = "ok" | "elegir" | "no_en_catalogo";
export type PedidoServicio = "pileta" | "zocalo" | "anafe" | "borde";

export interface PedidoApiPieza {
  descripcion: string;
  largo_m: number | null;
  ancho_m: number | null;
  falta_medida: boolean;
}
export interface PedidoApiDuda {
  id: string;
  sub_ambiente: string;
  sub_etiqueta: string;
  servicio: PedidoServicio;
  etiqueta: string;
  opciones: string[];
  valor: string | null;
  /** Se cargó solo porque ya estaba escrito (hasta que el operador lo cambie). */
  origen?: "plano" | "pedido";
  aviso?: string | null;
}
export interface PedidoApiFaltante {
  code: string;
  campo: string;
  ambiente?: string;
  mensaje: string;
}
export interface PedidoApiPresupuesto {
  id: string;
  letra: string;
  material: string | null;
  material_estado: PedidoMaterialEstado;
  opciones_material: string[];
  nota: string | null;
  estado: "listo" | "faltan_datos";
  confirmado: boolean;
  faltantes: PedidoApiFaltante[];
}
export interface PedidoApiAmbiente {
  clave: string;
  grupo: string;
  sub_ambiente: string;
  etiqueta: string;
  orden: number;
  grupo_orden: number;
  comparte_con: { clave: string; etiqueta: string } | null;
  /** Pedido repartido desde un plano (un presupuesto por material): no se agregan materiales. */
  sin_agregar_material?: boolean;
  pendientes: number;
  piezas: PedidoApiPieza[];
  dudas: PedidoApiDuda[];
  presupuestos: PedidoApiPresupuesto[];
}
export type PedidoObraOrigen = "brief" | "editado" | "cliente_localidad" | "plano";
export interface PedidoApiDatos {
  cliente?: string | null;
  cliente_del_plano?: boolean;
  contacto?: string | null;
  localidad?: string | null;
  plazo?: string | null;
  obra?: { valor: string; origen: PedidoObraOrigen };
  obra_plantilla?: string;
  /** La localidad la completó el sistema con la de Configuración. */
  localidad_por_defecto?: boolean;
  pendientes?: string[];
}
export interface PedidoApi {
  vista: "nueva";
  llave: boolean;
  raiz_id: string;
  pendientes_total: number;
  datos: PedidoApiDatos;
  ambientes: PedidoApiAmbiente[];
  sin_ambiente: string[];
}
export type PedidoApiRespuesta = PedidoApi | { vista: "vieja" };

/** Cuerpo de PATCH /pedido (valor null borra la respuesta). */
export interface PedidoPatchInput {
  datos?: {
    cliente?: string;
    telefono?: string;
    email?: string;
    localidad?: string;
    plazo?: string;
    obra?: string;
  };
  ambientes?: Array<{
    clave: string;
    respuestas: Partial<Record<PedidoServicio, string | null>>;
  }>;
}

export interface PedidoMedidaInput {
  descripcion: string;
  largo_mm: number;
  ancho_mm: number;
}

export interface PedidoFaltanteConfirmar {
  quote_id: string;
  letra: string;
  ambiente: string;
  campo: string;
  code: string;
  mensaje: string;
}

export interface PedidoConfirmarRespuesta {
  ok: boolean;
  presupuestos: Array<{ id: string; letra: string }>;
  primero: string;
}

/** Error de las escrituras del pedido: `detail:{code,…}` del backend. */
export class PedidoApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
    public detail: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "PedidoApiError";
  }
}

/** 422 pedido_incompleto de POST /pedido/confirmar (el backend no guardó nada). */
export class PedidoIncompletoError extends Error {
  constructor(public faltantes: PedidoFaltanteConfirmar[]) {
    super(faltantes.map((f) => f.mensaje).join(" · ") || "Faltan datos del pedido");
    this.name = "PedidoIncompletoError";
  }
}
