/**
 * Lo que el backend todavía no expone, cuando hay backend real configurado.
 * Nunca datos de ejemplo: las acciones fallan con un aviso y las lecturas vuelven vacías.
 */
import { ApiError, type AuditSnapshot, type PdfTrace, type PdfV2RevisionData } from "./types";

async function notAvailable(): Promise<never> {
  throw new ApiError("NOT_AVAILABLE", "Esta función todavía no está disponible.", 501);
}

export const updateContextForQuote = notAvailable;
export const regenerateDespiece = notAvailable;
export const triggerCalculation = notAvailable;
export const applyAutoFix = notAvailable;
export const getDashboardKpis = notAvailable;

export async function getValentinaBriefSummary(): Promise<string> {
  return "";
}

export async function getPdfTrace(): Promise<PdfTrace> {
  return { traceId: "—", promptVersion: "—", inputsHash: "—", snapshot: "—" };
}

export async function getPdfV2DiffData(): Promise<PdfV2RevisionData> {
  return { rows: [], summary: [], diffCount: 0, unchangedCount: 0 };
}

export async function getAuditSnapshot(): Promise<AuditSnapshot> {
  return {
    lastCall: { model: "—", scope: "—", tokensIn: 0, tokensOut: 0, latencyMs: 0 },
    trace: { traceId: "—", promptVersion: "—", temperature: "—", cacheHitPct: 0 },
    events: [],
    isEmpty: true,
  };
}
