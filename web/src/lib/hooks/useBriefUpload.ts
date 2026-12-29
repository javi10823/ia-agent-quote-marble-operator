/**
 * Hook que coordina el state machine del paso 1 (mockups 00 A/B/C).
 *
 * Estados:
 *   - idle: estado A o B (depende de si el form tiene planFile o no,
 *     manejado por el container).
 *   - submitting: estado C (procesando) — UI muestra skeleton +
 *     status-bar + botón cancelar.
 *   - error: cancel/error de validación o fallo del mock — UI vuelve
 *     a estado B con mensaje.
 *
 * Cancelación: `cancel()` aborta el AbortController. La promise del
 * mock client rechaza con AbortError, capturado abajo, y volvemos a
 * `idle` (el container preserva el form, así que el usuario sigue
 * en estado B).
 */
"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, createDraftQuote } from "../api";
import type { CreateDraftQuoteInput } from "../api/types";
import type { BriefFormData, BriefProgressItem, BriefUploadState } from "../types";

/** Identifica un pedido: mismos textos y mismos archivos. */
function requestKey(input: CreateDraftQuoteInput): string {
  const file = (f: File) => `${f.name}:${f.size}:${f.lastModified}`;
  return JSON.stringify([
    input.briefText,
    input.cliente,
    input.ambiente,
    input.plazo,
    input.planFile ? file(input.planFile) : null,
    (input.photos ?? []).map(file),
  ]);
}

export function useBriefUpload() {
  const router = useRouter();
  const [state, setState] = useState<BriefUploadState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<BriefProgressItem[]>([]);
  const abortRef = useRef<AbortController | null>(null);
  const startedAtRef = useRef(0);
  // Presupuesto ya creado cuyo procesamiento no se confirmó.
  const pendingRef = useRef<{ id: string; key: string } | null>(null);
  const [pendingQuoteId, setPendingQuoteId] = useState<string | null>(null);
  const setPending = (p: { id: string; key: string } | null) => {
    pendingRef.current = p;
    setPendingQuoteId(p?.id ?? null);
  };

  const onProgress = (text: string) => {
    const atSec = Math.round((Date.now() - startedAtRef.current) / 1000);
    setProgress((prev) =>
      prev[prev.length - 1]?.text === text ? prev : [...prev, { text, atSec }],
    );
  };

  /** Manda el pedido. Si un intento igual quedó sin confirmar, reusa ese presupuesto. */
  async function send(input: CreateDraftQuoteInput) {
    setState("submitting");
    setError(null);
    setProgress([]);
    startedAtRef.current = Date.now();
    abortRef.current = new AbortController();
    const key = requestKey(input);
    // Otro pedido: el pendiente anterior ya no corresponde a lo que se está mandando.
    if (pendingRef.current && pendingRef.current.key !== key) setPending(null);

    try {
      const result = await createDraftQuote(input, {
        signal: abortRef.current.signal,
        onProgress,
        existingQuoteId: pendingRef.current?.key === key ? pendingRef.current.id : undefined,
        onCreated: (id) => setPending({ id, key }),
      });
      setPending(null);
      router.push(`/quotes/${result.id}/contexto`);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        // Cancelación voluntaria → vuelta a estado B (form preservado)
        setState("idle");
        return;
      }
      // El presupuesto pendiente ya no existe (borrado o limpiado): no insistir con él.
      if (err instanceof ApiError && err.status === 404) setPending(null);
      setError(err instanceof ApiError ? err.message : "Error inesperado. Intentá de nuevo.");
      setState("error");
    }
  }

  async function submit(form: BriefFormData) {
    // Sprint 4 paso-1-chips-brief-libre: planFile YA NO es required ·
    // permitimos submit con text-only (briefText ≥50 chars) o chips llenos
    // (cliente+ambiente). El componente CTA controla la habilitación.
    await send({
      planFile: form.planFile,
      photos: form.photos.length > 0 ? form.photos : undefined,
      briefText: form.briefText || undefined,
      cliente: form.cliente || undefined,
      ambiente: form.ambiente || undefined,
      plazo: form.plazo || undefined,
    });
  }

  /** Sprint 4 paso-1-chips-brief-libre · "Cargar a mano →" del mockup A/B.
   * Crea Quote draft sin plan ni brief · backend recibe message
   * "(carga manual sin brief)" para que el audit log lo distinga del
   * flow normal · redirect a /contexto donde el operador completa todo
   * a mano (futuro sub-PR `paso-1-partial-commit` hace este flow más rico). */
  async function submitManual() {
    await send({ planFile: null, briefText: "(carga manual sin brief)" });
  }

  function openPending() {
    if (pendingRef.current) router.push(`/quotes/${pendingRef.current.id}/contexto`);
  }

  function cancel() {
    abortRef.current?.abort();
  }

  function reset() {
    setError(null);
    setState("idle");
  }

  return {
    state,
    error,
    progress,
    pendingQuoteId,
    openPending,
    submit,
    submitManual,
    cancel,
    reset,
  };
}
