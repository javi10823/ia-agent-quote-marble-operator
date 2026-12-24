from pydantic import BaseModel, Field
from typing import Optional, Union, Literal
from datetime import datetime
from app.models.quote import QuoteStatus


class SinkTypeSchema(BaseModel):
    """Tipo de bacha: simple/doble + montaje arriba/abajo."""
    basin_count: Literal["simple", "doble"]
    mount_type: Literal["arriba", "abajo"]


class QuoteListResponse(BaseModel):
    id: str
    client_name: str
    project: str
    material: Optional[str]
    total_ars: Optional[float]
    total_usd: Optional[float]
    status: QuoteStatus
    pdf_url: Optional[str]
    excel_url: Optional[str]
    drive_url: Optional[str]
    drive_pdf_url: Optional[str] = None
    drive_excel_url: Optional[str] = None
    parent_quote_id: Optional[str] = None
    quote_kind: Optional[str] = "standard"
    # PR #19 — flag para mostrar badge OBRA en dashboard. Antes solo se
    # mostraba para quote_kind='building_parent' (edificios multi-material),
    # dejando los edificios single-material sin marca visible.
    is_building: Optional[bool] = False
    comparison_group_id: Optional[str] = None
    source: Optional[str] = "operator"
    is_read: bool = True
    client_phone: Optional[str] = None
    client_email: Optional[str] = None
    localidad: Optional[str] = None
    colocacion: Optional[bool] = None
    pileta: Optional[str] = None
    sink_type: Optional[SinkTypeSchema] = None
    anafe: Optional[bool] = None
    pieces: Optional[list] = None
    conversation_id: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class QuoteDetailResponse(QuoteListResponse):
    messages: list
    quote_breakdown: Optional[dict] = None
    source_files: Optional[list] = None
    # PR #18 — expuestos al frontend para que ResumenObraCard y
    # EmailDraftCard rendericen. Antes quedaban en la DB pero el
    # endpoint /api/quotes/:id no los devolvía → cards invisibles.
    resumen_obra: Optional[dict] = None
    email_draft: Optional[dict] = None
    # PR #24 — PDF de Condiciones (solo edificios). Frontend lo muestra
    # como card debajo del PDF principal cuando is_building=True.
    condiciones_pdf: Optional[dict] = None
    # PR #400 — Payload crudo del POST /api/v1/quote (solo source="web").
    # El frontend lo usa para el botón "Copiar solicitud web" — dump literal
    # de lo que mandó el bot externo, útil para debug del bot vs backend.
    web_input: Optional[dict] = None
    # PR #442 — flag computado: True si el operador editó el quote
    # después de la última generación/regenerate del PDF. Frontend
    # muestra banner "PDF desactualizado · Regenerar" cuando se
    # cumple. Computado en `GET /quotes/{id}` desde change_history
    # vs updated_at — no es columna persistida.
    pdf_outdated: Optional[bool] = None
    pdf_generated_at: Optional[datetime] = None


class QuoteCompareItem(BaseModel):
    id: str
    # Nombre del presupuesto («Cocina + Isla opción 1»): la pantalla del Paso 2 lo muestra en la lista del pedido.
    project: Optional[str] = None
    material: Optional[str]
    total_ars: Optional[float]
    total_usd: Optional[float]
    status: QuoteStatus
    pdf_url: Optional[str]
    excel_url: Optional[str] = None
    drive_url: Optional[str] = None
    quote_breakdown: Optional[dict] = None
    quote_kind: Optional[str] = None

    model_config = {"from_attributes": True}


class QuoteCompareResponse(BaseModel):
    parent_id: str
    client_name: str
    project: str
    quotes: list[QuoteCompareItem]


class CreateQuoteRequest(BaseModel):
    status: Optional[QuoteStatus] = None


class DespieceFeedbackRequest(BaseModel):
    """Por qué el operador corrigió una pieza del despiece."""
    action: str  # "edit" | "add" | "delete"
    reason: str
    piece_id: str
    piece_label: str = ""
    note: Optional[str] = None
    before: Optional[dict] = None
    after: Optional[dict] = None
    was_flagged: bool = False


class QuoteStatusUpdate(BaseModel):
    status: QuoteStatus


class PatchPieceInput(BaseModel):
    description: str = Field(..., max_length=200)
    largo: float = Field(..., gt=0, le=20)
    prof: Optional[float] = Field(None, gt=0, le=5)
    alto: Optional[float] = Field(None, gt=0, le=5)


class QuotePatchRequest(BaseModel):
    status: Optional[QuoteStatus] = None
    client_name: Optional[str] = Field(None, max_length=500)
    client_phone: Optional[str] = Field(None, max_length=100)
    client_email: Optional[str] = Field(None, max_length=200)
    project: Optional[str] = Field(None, max_length=500)
    material: Optional[Union[str, list[str]]] = None
    pieces: Optional[list[PatchPieceInput]] = None
    localidad: Optional[str] = Field(None, max_length=200)
    colocacion: Optional[bool] = None
    pileta: Optional[str] = Field(None, max_length=50)
    sink_type: Optional[SinkTypeSchema] = None
    anafe: Optional[bool] = None
    conversation_id: Optional[str] = Field(None, max_length=100)
    origin: Optional[str] = Field(None, pattern=r"^(web|operator)$")
    notes: Optional[str] = None
    parent_quote_id: Optional[str] = Field(None, max_length=200)
    # PR #437 (P1.2) — delivery_days NO existe como columna en Quote;
    # vive solo en `quote_breakdown.delivery_days` (JSON). El endpoint
    # PATCH lo acepta y el handler lo persiste en el JSON. Sin esto,
    # el frontend no podía agregar EditableField de demora — el fix
    # del PR #436 (en `update_quote` del agent) cubría solo la ruta
    # de chat con Sonnet.
    delivery_days: Optional[str] = Field(None, max_length=200)


class AmbienteServiciosIn(BaseModel):
    """Lo que contestó el operador para UN ambiente (cocina, baño…): su pileta, zócalo y anafe."""
    clave: str = Field(..., max_length=50)
    pileta: Optional[str] = Field(None, max_length=50)
    pileta_qty: Optional[int] = Field(None, ge=1, le=20)
    zocalo: Optional[str] = Field(None, max_length=100)
    anafe: Optional[bool] = None


class ContextAmbientesRequest(BaseModel):
    """Respuestas por ambiente que el operador va contestando en el Paso 2 (se guardan al tocar, sin confirmar)."""
    ambientes: list[AmbienteServiciosIn] = Field(..., max_length=12)


class PedidoObraIn(BaseModel):
    valor: str = Field(..., max_length=500)
    origen: Optional[str] = Field(None, pattern=r"^(cliente_localidad|editado|brief)$")


class PedidoDatosIn(BaseModel):
    """Datos generales del pedido (se guardan en TODOS sus presupuestos). `obra` puede ser un texto (queda «editada»)
    o {valor, origen}; con origen «cliente_localidad» y el valor de la plantilla sigue siendo la obra por defecto."""
    cliente: Optional[str] = Field(None, max_length=500)
    telefono: Optional[str] = Field(None, max_length=100)
    email: Optional[str] = Field(None, max_length=200)
    localidad: Optional[str] = Field(None, max_length=200)
    plazo: Optional[str] = Field(None, max_length=200)
    obra: Optional[PedidoObraIn | str] = None


class PedidoAmbienteIn(BaseModel):
    """Respuestas de UN ambiente del riel (`clave` = la del GET /pedido): pileta, zocalo, anafe, borde. null borra."""
    clave: str = Field(..., max_length=60)
    respuestas: dict[str, Optional[str | bool]] = Field(..., max_length=6)


class PedidoPatchRequest(BaseModel):
    datos: Optional[PedidoDatosIn] = None
    ambientes: Optional[list[PedidoAmbienteIn]] = Field(None, max_length=20)


class PedidoConfirmarRequest(BaseModel):
    """Confirma TODO el pedido de una vez. `datos` y `ambientes` son lo último que tocó el operador (como el PATCH):
    se validan y se guardan junto con la confirmación."""
    datos: Optional[PedidoDatosIn] = None
    ambientes: Optional[list[PedidoAmbienteIn]] = Field(None, max_length=20)


class PedidoMaterialIn(BaseModel):
    """Agrega material(es) a un ambiente: `material` (uno del catálogo) o `copiar_de` (clave de otro ambiente)."""
    material: Optional[str] = Field(None, max_length=500)
    copiar_de: Optional[str] = Field(None, max_length=60)


class PedidoPresupuestoPatch(BaseModel):
    """Elige el material de un presupuesto que lo tiene que elegir («dos opciones de mármol»)."""
    material: str = Field(..., min_length=1, max_length=500)


class PedidoMedidaIn(BaseModel):
    """Carga la medida de una pieza que el pedido nombró sin medida (largo × ancho, en mm)."""
    descripcion: str = Field(..., min_length=1, max_length=200)
    largo_mm: float = Field(..., gt=0, le=20000)
    ancho_mm: float = Field(..., gt=0, le=20000)


class ContextConfirmRequest(BaseModel):
    """Datos del Paso 2 (contexto). Lo que no viene se toma de lo ya guardado en el presupuesto."""
    client_name: Optional[str] = Field(None, max_length=500)
    project: Optional[str] = Field(None, max_length=500)
    material: Optional[str] = Field(None, max_length=500)
    localidad: Optional[str] = Field(None, max_length=200)
    anafe: Optional[bool] = None
    colocacion: Optional[bool] = None
    pileta: Optional[str] = Field(None, max_length=50)
    zocalo: Optional[str] = Field(None, max_length=100)
    plazo: Optional[str] = Field(None, max_length=200)
    forma_pago: Optional[str] = Field(None, max_length=200)
    tipo_obra: Optional[str] = Field(None, pattern=r"^(particular|edificio)$")
    # Con 2+ ambientes: una respuesta por ambiente (reemplaza a `pileta`, `zocalo` y, si corresponde, `anafe`).
    ambientes: Optional[list[AmbienteServiciosIn]] = None
    # Otros materiales para las MISMAS piezas: cada uno genera su propio presupuesto (hasta 4 extra).
    materiales_extra: Optional[list[str]] = Field(None, max_length=4)


class DeriveMaterialRequest(BaseModel):
    """Create a new quote derived from an existing one with a different material.
    Copies client/project/pieces/options, recalculates everything from scratch."""
    material: str = Field(..., min_length=1, max_length=500)
    thickness_mm: Optional[int] = Field(None, ge=1, le=100)


# ─── Sprint 4 audit-trail-copy ──────────────────────────────────────────
# Response del endpoint `GET /api/quotes/{id}/audit-log`. Agrega eventos
# timeline + token usage + breakdown snapshot · wire-only sin migración.


class AuditLogEventItem(BaseModel):
    """Una fila de la timeline (audit_events row · subset relevante)."""
    created_at: datetime
    event_type: str
    source: str
    summary: str
    payload: dict
    success: bool
    error_message: Optional[str] = None
    elapsed_ms: Optional[int] = None
    turn_index: Optional[int] = None
    request_id: Optional[str] = None

    class Config:
        from_attributes = True


class AuditLogTokensSummary(BaseModel):
    """Suma de TokenUsage rows para este quote (todas las turnas)."""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    iterations: int = 0
    models_used: list[str] = Field(default_factory=list)


class AuditLogToolUsage(BaseModel):
    """Agregación por tool_name (derivada de eventos agent.tool_result)."""
    tool_name: str
    count: int
    total_ms: int
    error_count: int = 0


class AuditLogMeta(BaseModel):
    """Cabecera con metadatos del quote."""
    quote_id: str
    status: str
    client_name: Optional[str] = None
    project: Optional[str] = None
    material: Optional[str] = None
    total_ars: Optional[float] = None
    total_usd: Optional[float] = None
    created_at: datetime
    updated_at: datetime


class AuditLogResponse(BaseModel):
    """Response del endpoint `GET /api/quotes/{id}/audit-log`. Agrega 3
    tablas (audit_events + token_usage + Quote) en payload único para
    el botón "Copiar audit" del topbar y la página /audit.

    Cuando `full=false` (default), el array `events` se trunca a un
    máximo razonable (events_limit) y `events_truncated=True` para
    evitar payloads enormes en quotes con >150 eventos (debug activado).
    Errors se reportan siempre completos (sin trunc)."""
    meta: AuditLogMeta
    input_message: Optional[str] = None
    plan_files: list[str] = Field(default_factory=list)
    events: list[AuditLogEventItem]
    events_total: int
    events_truncated: bool = False
    chat_duration_ms: Optional[int] = None
    tokens: AuditLogTokensSummary
    tools_used: list[AuditLogToolUsage] = Field(default_factory=list)
    quote_breakdown: Optional[dict] = None
    errors: list[AuditLogEventItem] = Field(default_factory=list)


# ── PieceList REST · sub-PR sprint-4/despiece-real-wire ──────────────────
# Cierra el gap del frontend `useDespiece` hook que usaba 100% mocks. Sólo
# `listPiecesForQuote` se cablea real en este sub-PR; las 4 mutaciones
# (update/add/delete/regenerate) siguen mock-only hasta sub-PR siguiente
# que migre al modelo agentic via /chat (no CRUD plano).
# Shape mirroreado del frontend `web/src/lib/api/types.ts:172-212`.


class PieceOptionsSchema(BaseModel):
    pileta: Optional[dict] = None
    anafe: bool = False
    tomas: Optional[int] = None
    alzada: bool = False
    regrueso_mm: Optional[int] = None


class PieceSchema(BaseModel):
    id: str
    type: str  # "encimera" | "zocalo" | "alzada" | "frente" | "isla" | string
    label: str
    sublabel: Optional[str] = None
    width_mm: float
    depth_mm: float
    quantity: int = 1
    options: PieceOptionsSchema = Field(default_factory=PieceOptionsSchema)
    origin: str = "IA"  # "IA" | "EDITADO" | "AGREGADO_MANUAL"
    confidence: Optional[float] = None
    extracted_from: Optional[str] = None
    edited: bool = False
    needs_review: bool = False
    review_reason: Optional[str] = None
    ambiente: Optional[str] = None  # sector del despiece; con varios, la tabla va en secciones
    ambiente_etiqueta: Optional[str] = None


class PieceEditRequest(BaseModel):
    """Cambios a una pieza del despiece, aplicados por código (sin modelo)."""
    label: Optional[str] = Field(None, max_length=200)
    width_mm: Optional[float] = Field(None, gt=0, le=20000)
    depth_mm: Optional[float] = Field(None, gt=0, le=20000)
    quantity: Optional[int] = Field(None, ge=1, le=999)
    type: Optional[str] = Field(None, max_length=30)


class PieceAddRequest(BaseModel):
    type: str = Field("encimera", max_length=30)
    label: Optional[str] = Field(None, max_length=200)
    width_mm: float = Field(..., gt=0, le=20000)
    depth_mm: Optional[float] = Field(None, gt=0, le=20000)
    quantity: int = Field(1, ge=1, le=999)
    ambiente: Optional[str] = Field(None, max_length=80)


class PendingAnswerItem(BaseModel):
    id: str = Field(..., max_length=60)
    value: str = Field(..., max_length=60)
    label: Optional[str] = Field(None, max_length=200)
    detail: Optional[str] = Field(None, max_length=200)


class PendingAnswersRequest(BaseModel):
    """Respuestas del operador a las preguntas pendientes del despiece."""
    answers: list[PendingAnswerItem] = Field(default_factory=list, max_length=20)
    note: Optional[str] = Field(None, max_length=500)  # texto libre para el taller (no cambia el cálculo)


class QuoteOptionsRequest(BaseModel):
    """Opciones del presupuesto entero (no de una pieza). Solo se aplican las que vienen."""
    pileta: Optional[str] = Field(None, max_length=30)      # empotrada_johnson | empotrada_cliente | apoyo | "" (sin pileta)
    pileta_sku: Optional[str] = Field(None, max_length=120)
    pileta_qty: Optional[int] = Field(None, ge=0, le=99)
    anafe: Optional[bool] = None
    tomas_qty: Optional[int] = Field(None, ge=0, le=99)
    regrueso_ml: Optional[float] = Field(None, ge=0, le=500)
    colocacion: Optional[bool] = None


class PieceListResponse(BaseModel):
    pieces: list[PieceSchema] = Field(default_factory=list)
    status: str  # "pending" | "inferring" | "done" | "failed"
    timeline: list = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    # Resumen del despiece (qué detectó, qué falta, preguntas). Opcional: presupuestos viejos y mocks no lo traen.
    summary: Optional[dict] = None
    # Avisos del vigía (medidas raras). Solo informan: nunca bloquean. Campo aparte de `warnings`.
    alertas: list[dict] = Field(default_factory=list)


# ── Calculation Response · sub-PR sprint-4/calculation-real-wire ──────────
# Cierra el gap del paso 4 que consumía 100% mocks. Solo `getCalculationForQuote`
# se cablea real en este sub-PR; `triggerCalculation` y `applyAutoFix` siguen
# mock-only hasta sub-PR siguiente (decisión: trigger ya está cubierto por
# agent loop · applyAutoFix es caso nicho mockup 08 patch error).
# Shape mirroreado del frontend `web/src/lib/api/types.ts:267-342` (CalcStatus,
# MaterialRow, LaborRowData, MermaSection, PiletaSection, FleteRow, GrandTotals,
# DatosPdfDefaults, ValentinaAdjustment, CalculationResult).


class AuditEntrySchema(BaseModel):
    kind: str  # "SOURCE" | "REGLA" | "CALC" | "IVA" | "SUMA"
    text: str


class MaterialRowSchema(BaseModel):
    label: str
    sub: Optional[str] = None
    qty: str
    unit: str
    total: str
    variant: Optional[str] = None  # "default" | "discount" | "subtotal"
    audit: Optional[list[AuditEntrySchema]] = None


class LaborRowDataSchema(BaseModel):
    sku: str
    label: str
    sub: Optional[str] = None
    qty: str
    basePrice: str
    # Precio unitario con IVA, el que imprime el PDF (cantidad × unitario = total).
    unitPrice: Optional[str] = None
    iva: str
    total: str
    audit: Optional[list[AuditEntrySchema]] = None


class MermaSobranteToggleSchema(BaseModel):
    label: str
    defaultChecked: bool


class MermaErrorRowSchema(BaseModel):
    label: str
    detail: str
    fixLabel: str


class MermaSectionSchema(BaseModel):
    status: str  # "na" | "aplica" | "error"
    chipLabel: str
    sub: Optional[str] = None
    rows: Optional[list[MaterialRowSchema]] = None
    sobranteToggle: Optional[MermaSobranteToggleSchema] = None
    stockToggle: Optional[MermaSobranteToggleSchema] = None
    errorRow: Optional[MermaErrorRowSchema] = None


class PiletaSectionSchema(BaseModel):
    chipLabel: str
    variant: str  # "na" | "info"
    sub: Optional[str] = None


class FleteRowSchema(BaseModel):
    zona: str
    qty: str
    basePrice: str
    total: str
    audit: Optional[list[AuditEntrySchema]] = None


class GrandTotalsCurrencySchema(BaseModel):
    value: str
    meta: str


class GrandTotalsSchema(BaseModel):
    ars: GrandTotalsCurrencySchema
    usd: GrandTotalsCurrencySchema
    warnDetail: Optional[str] = None


class DatosPdfDefaultsSchema(BaseModel):
    plazo: str
    anticipoPct: str
    saldo: str
    envio: str
    notas: str
    vigenciaDias: str


class ValentinaAdjustmentSchema(BaseModel):
    text: str


class CalculationResponse(BaseModel):
    quoteId: str
    status: str  # "pending" | "ok" | "error"
    bannerSummary: str
    bannerAdjustments: list[ValentinaAdjustmentSchema] = Field(default_factory=list)
    material: dict  # {"rows": list[MaterialRowSchema], "subtotal": str}
    merma: MermaSectionSchema
    labor: dict  # {"rows": list[LaborRowDataSchema], "subtotal": str}
    piletas: PiletaSectionSchema
    flete: FleteRowSchema
    totals: GrandTotalsSchema
    patchError: Optional[dict] = None
    datosPdf: DatosPdfDefaultsSchema
    # Correcciones a mano del operador (paso 4): líneas editables + estado de las ediciones.
    lines: list[dict] = Field(default_factory=list)
    hasEdits: bool = False
    editsLost: bool = False  # había ediciones y un recálculo posterior las descartó
    # Avisos del vigía (medidas raras, precio lejos del catálogo). Solo informan: nunca bloquean.
    alertas: list[dict] = Field(default_factory=list)


class CalcLineEditRequest(BaseModel):
    """Corrección a mano de una línea del cálculo: eliminar, cambiar precio o cantidad."""
    action: str  # "set_price" | "set_qty" | "delete"
    value: Optional[float] = None
