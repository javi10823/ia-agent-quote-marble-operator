/**
 * Selector del client v2 · Sprint 3 api-integration · B3 incremental.
 *
 * Feature flag `NEXT_PUBLIC_API_URL`: si está definida → las 3 funciones
 * wireadas usan el backend real; si no → mocks (default CI + dev local).
 *
 * Lo que todavía no tiene endpoint usa `unavailable.ts` con backend real
 * (falla o vuelve vacío) y el mock solo sin backend.
 *
 * El resto del frontend importa `from "@/lib/api"` sin enterarse del switch.
 */
import * as mocks from "./mocks";
import * as real from "./real";
import * as unavailable from "./unavailable";

const USE_REAL_API =
  !!process.env.NEXT_PUBLIC_API_URL && process.env.NEXT_PUBLIC_API_URL.length > 0;

/* ─── Wireadas contra real cuando el flag está activo ────────────── */
export const streamChat = USE_REAL_API ? real.streamChat : mocks.streamChat;
export const listQuotes = USE_REAL_API ? real.listQuotes : mocks.listQuotes;
export const getQuoteMetadata = USE_REAL_API ? real.getQuoteMetadata : mocks.getQuoteMetadata;
/* Sprint 4 paso-1-real · wire del brief upload contra el backend Railway
   (POST /api/quotes → POST /api/quotes/{id}/chat con SSE drained internamente). */
export const createDraftQuote = USE_REAL_API ? real.createDraftQuote : mocks.createDraftQuote;

/* Sprint 4 paso-2-context-wire-real · wire del paso 2 contexto contra el
   backend Railway (GET /api/quotes/{id} + adapter sobre quote_breakdown).
   Cuando NEXT_PUBLIC_API_URL está definida → real client.getContextForQuote
   con bearer SSR + adapter `breakdownToContext()`. Sin env var → mock canon. */
export const getContextForQuote = USE_REAL_API ? real.getContextForQuote : mocks.getContextForQuote;

/* ─── Sin endpoint: ver unavailable.ts ────────────────────────────── */
export const updateContextForQuote: typeof mocks.updateContextForQuote = USE_REAL_API
  ? unavailable.updateContextForQuote
  : mocks.updateContextForQuote;
export const confirmarAnomalias = USE_REAL_API ? real.confirmarAnomalias : mocks.confirmarAnomalias;
export const reopenContext = USE_REAL_API ? real.reopenContext : mocks.reopenContext;
export const confirmContext = USE_REAL_API ? real.confirmContext : mocks.confirmContext;
export const saveContextAmbientes = USE_REAL_API
  ? real.saveContextAmbientes
  : mocks.saveContextAmbientes;
/* Paso 2 por ambiente (vista nueva detrás de la llave del backend). */
export const getPedido = USE_REAL_API ? real.getPedido : mocks.getPedido;
export const patchPedido = USE_REAL_API ? real.patchPedido : mocks.patchPedido;
export const addPedidoMaterial = USE_REAL_API ? real.addPedidoMaterial : mocks.addPedidoMaterial;
export const setPedidoMaterial = USE_REAL_API ? real.setPedidoMaterial : mocks.setPedidoMaterial;
export const deletePedidoPresupuesto = USE_REAL_API
  ? real.deletePedidoPresupuesto
  : mocks.deletePedidoPresupuesto;
export const addPedidoMedida = USE_REAL_API ? real.addPedidoMedida : mocks.addPedidoMedida;
export const confirmarPedido = USE_REAL_API ? real.confirmarPedido : mocks.confirmarPedido;
export const enviarContextoConfirmado = USE_REAL_API
  ? real.enviarContextoConfirmado
  : mocks.enviarContextoConfirmado;
export const _resetPedidoStore = mocks._resetPedidoStore;
export const suggestMaterials = USE_REAL_API ? real.suggestMaterials : mocks.suggestMaterials;
/* Contexto editable: en modo real SOLO `project` se persiste (PATCH
   /api/quotes/{id}); el resto de los campos es edición local sin backend
   (deuda · ver useContextForm). */
export const IS_REAL_API = USE_REAL_API;
export const getQuoteOptions = real.getQuoteOptions;
export const deleteQuotes = real.deleteQuotes;
export const markQuoteRead = real.markQuoteRead;
export const getQuoteRaw = real.getQuoteRaw;
export const saveContextNote = real.saveContextNote;
export const getPlansStatus = real.getPlansStatus;
export const readPlans = real.readPlans;
export const getBusinessRulesOverview = real.getBusinessRulesOverview;
export type { BusinessRule, BusinessRulesSection } from "./real";
export const patchQuoteOptions = real.patchQuoteOptions;
export type { QuoteOptions, QuoteOptionsResponse } from "./real";
export const patchQuoteFields = USE_REAL_API ? real.patchQuoteFields : mocks.patchQuoteFields;
export const patchQuoteProject = USE_REAL_API ? real.patchQuoteProject : mocks.patchQuoteProject;
export const getDashboardKpis: typeof mocks.getDashboardKpis = USE_REAL_API
  ? unavailable.getDashboardKpis
  : mocks.getDashboardKpis;
export const getValentinaBriefSummary: typeof mocks.getValentinaBriefSummary = USE_REAL_API
  ? unavailable.getValentinaBriefSummary
  : mocks.getValentinaBriefSummary;
/* Sprint 4 despiece-real-wire · `listPiecesForQuote` wireada contra
   `GET /api/quotes/{id}/pieces` (backend serializa desde dual_read_result).
   Sprint 4 despiece-mutations-agentic-wire · 3 mutaciones cableadas al
   chat endpoint con mensajes NL (card_editor.py · PR #79).
   `regenerateDespiece` sigue mock-only · no tiene equivalente agentic
   directo · deuda explícita. */
export const listPiecesForQuote = USE_REAL_API ? real.listPiecesForQuote : mocks.listPiecesForQuote;
export const answerPendingQuestions = USE_REAL_API
  ? real.answerPendingQuestions
  : mocks.answerPendingQuestions;
export const updatePieceForQuote = USE_REAL_API
  ? real.updatePieceForQuote
  : mocks.updatePieceForQuote;
export const addPieceForQuote = USE_REAL_API ? real.addPieceForQuote : mocks.addPieceForQuote;
export const deletePieceForQuote = USE_REAL_API
  ? real.deletePieceForQuote
  : mocks.deletePieceForQuote;
export const regenerateDespiece: typeof mocks.regenerateDespiece = USE_REAL_API
  ? unavailable.regenerateDespiece
  : mocks.regenerateDespiece;

/* Sprint 4 derive-material-ui-wire · clonar quote con otro material.
   getMaterialsList: 9 fetch paralelos a /api/catalog/materials-*.
   deriveMaterialForQuote: POST /api/quotes/{id}/derive-material. */
export const getMaterialsList = USE_REAL_API ? real.getMaterialsList : mocks.getMaterialsList;
export const deriveMaterialForQuote = USE_REAL_API
  ? real.deriveMaterialForQuote
  : mocks.deriveMaterialForQuote;
export type { MaterialOption, DeriveMaterialResponse } from "./real";

/* Variantes del presupuesto (padre + derivados con otro material). */
export const listQuoteVariants = USE_REAL_API ? real.listQuoteVariants : mocks.listQuoteVariants;
export const fetchComparePdf = USE_REAL_API ? real.fetchComparePdf : mocks.fetchComparePdf;
export type { QuoteVariant, DespieceFeedbackPayload } from "./real";
export const getGmailStatus = USE_REAL_API ? real.getGmailStatus : mocks.getGmailStatus;
export const getGmailConnectUrl = USE_REAL_API ? real.getGmailConnectUrl : mocks.getGmailConnectUrl;
export const disconnectGmail = USE_REAL_API ? real.disconnectGmail : mocks.disconnectGmail;
export const listGmailRequests = USE_REAL_API ? real.listGmailRequests : mocks.listGmailRequests;
export const syncGmail = USE_REAL_API ? real.syncGmail : mocks.syncGmail;
export const dismissGmailRequest = USE_REAL_API
  ? real.dismissGmailRequest
  : mocks.dismissGmailRequest;
export const createQuoteFromGmail = USE_REAL_API
  ? real.createQuoteFromGmail
  : mocks.createQuoteFromGmail;
export type { GmailStatus, GmailRequest, GmailSyncResult } from "./real";
export const sendDespieceFeedback = USE_REAL_API
  ? real.sendDespieceFeedback
  : mocks.sendDespieceFeedback;

/* ─── Cálculo (paso 4) · Sprint 4 calculation-real-wire ──────────────────
   getCalculationForQuote: wireada contra GET /api/quotes/{id}/calculation
   (backend serializa breakdown residential al shape CalculationResult).
   triggerCalculation y applyAutoFix siguen mock-only · deuda explícita:
   - triggerCalculation: el cálculo real se dispara via agent loop cuando
     Marina edita pieces (post-#514). Botón "↻ Re-calcular" es legacy del
     mockup · sub-PR aparte si Marina pide explícito.
   - applyAutoFix: caso nicho del mockup 08 patch error · validators
     post-#506/#511 limpian inconsistencias antes que aparezca. */
export const getCalculationForQuote = USE_REAL_API
  ? real.getCalculationForQuote
  : mocks.getCalculationForQuote;
export const triggerCalculation: typeof mocks.triggerCalculation = USE_REAL_API
  ? unavailable.triggerCalculation
  : mocks.triggerCalculation;
export const editCalculationLine = USE_REAL_API
  ? real.editCalculationLine
  : mocks.editCalculationLine;
export const restoreCalculationLine = USE_REAL_API
  ? real.restoreCalculationLine
  : mocks.restoreCalculationLine;
export type { CalcLineAction } from "./real";
export const applyAutoFix: typeof mocks.applyAutoFix = USE_REAL_API
  ? unavailable.applyAutoFix
  : mocks.applyAutoFix;

/* ─── Observability · Sprint 3 observability-per-row · mockup 13 ── */
export const getAuditSnapshot: typeof mocks.getAuditSnapshot = USE_REAL_API
  ? unavailable.getAuditSnapshot
  : mocks.getAuditSnapshot;

/* ─── Paso 5 PDF · Sprint 4 paso-5-pdf-preview · mockup 18 ── */
export const getPdfTrace: typeof mocks.getPdfTrace = USE_REAL_API
  ? unavailable.getPdfTrace
  : mocks.getPdfTrace;

/* ─── Paso 5 estado C · Sprint 4 paso-5-c-generado · mockup 20
   Wire real con sub-PR paso-5-pdf-real-wire · cierra el MVP loop. */
export const triggerPdfGeneration = USE_REAL_API
  ? real.triggerPdfGeneration
  : mocks.triggerPdfGeneration;
export const getPdfGeneratedInfo = USE_REAL_API
  ? real.getPdfGeneratedInfo
  : mocks.getPdfGeneratedInfo;

/* ─── Paso 5 estado D · Sprint 4 paso-5-d-revision-v2 · mockup 21
   `triggerPdfV2Generation` wirea contra POST /quotes/{id}/regenerate.
   `getPdfV2DiffData` SIGUE en mock · backend no expone diff v1 vs v2
   todavía (sub-PR posterior `paso-5-v2-diff-real`). */
export const getPdfV2DiffData: typeof mocks.getPdfV2DiffData = USE_REAL_API
  ? unavailable.getPdfV2DiffData
  : mocks.getPdfV2DiffData;
export const triggerPdfV2Generation = USE_REAL_API
  ? real.triggerPdfV2Generation
  : mocks.triggerPdfV2Generation;

/* ─── Audit trail copy · Sprint 4 audit-trail-copy ────────────────── */
export const getAuditLog = USE_REAL_API ? real.getAuditLog : mocks.getAuditLog;

/* ─── Catálogo · viewer + Dux importer + backups · sub-PR 22.2.b ───
   Los 8 endpoints catalog mapean limpio a REST → wire real con el flag
   activo · mocks deterministas en CI/dev. */
export const listCatalogs = USE_REAL_API ? real.listCatalogs : mocks.listCatalogs;
export const getCatalog = USE_REAL_API ? real.getCatalog : mocks.getCatalog;
export const listBackups = USE_REAL_API ? real.listBackups : mocks.listBackups;
export const restoreBackup = USE_REAL_API ? real.restoreBackup : mocks.restoreBackup;
export const importPreview = USE_REAL_API ? real.importPreview : mocks.importPreview;
export const importApply = USE_REAL_API ? real.importApply : mocks.importApply;

/* ─── Catalog config · sub-PR 22.2.a config-ui-page ──────────────── */
export const getCatalogConfig = USE_REAL_API ? real.getCatalogConfig : mocks.getCatalogConfig;
export const updateCatalogConfig = USE_REAL_API
  ? real.updateCatalogConfig
  : mocks.updateCatalogConfig;
export const getConfigCampos = USE_REAL_API ? real.getConfigCampos : mocks.getConfigCampos;
export const saveConfigCampos = USE_REAL_API ? real.saveConfigCampos : mocks.saveConfigCampos;
export const getVigiaCalibracion = USE_REAL_API ? real.getVigiaCalibracion : mocks.getVigiaCalibracion;
export const getIaMetricas = USE_REAL_API ? real.getIaMetricas : mocks.getIaMetricas;
export const _resetCatalogConfigStore = mocks._resetCatalogConfigStore;

/* ─── Helpers de test (reset de stores in-memory del mock) ───────── */
export const _resetContextStore = mocks._resetContextStore;
export const _resetPiecesStore = mocks._resetPiecesStore;
export const _resetCalcStore = mocks._resetCalcStore;
export const _resetGeneratedStore = mocks._resetGeneratedStore;

/* ─── Tipos + helpers puros + constantes ─────────────────────────── */
export * from "./types";
