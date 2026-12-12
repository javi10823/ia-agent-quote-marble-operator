/**
 * Hook que gestiona el form del paso 2 (contexto):
 *   - load inicial via getContextForQuote
 *   - updateField parcial via updateContextForQuote
 *   - flag isDirty (algún field tiene `edited: true`)
 *   - estado loading | idle | saving | error
 *
 * Cancela cualquier load/save pendiente al desmontar (AbortController).
 */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  getContextForQuote,
  updateContextForQuote,
  patchQuoteProject,
  patchQuoteFields,
  saveContextNote,
  IS_REAL_API,
  type ContextData,
  type ContextResponse,
} from "../api";
import type { ContextFormState } from "../types";
import { parseContact } from "../contactParse";

const NOTE_LABELS: Record<string, string> = {
  tipologia: "Tipología",
  tipo_obra: "Tipo de obra",
  pileta: "Pileta",
  zocalo: "Zócalo",
  regrueso: "Frentín / Regrueso",
};

export function useContextForm(quoteId: string) {
  const [context, setContext] = useState<ContextResponse | null>(null);
  const [state, setState] = useState<ContextFormState>("loading");
  const [error, setError] = useState<string | null>(null);
  // Errores de GUARDADO (no de carga): no reemplazan el form.
  const [fieldError, setFieldError] = useState<string | null>(null);
  const saveAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    let aborted = false;
    const ctrl = new AbortController();
    setState("loading");
    setError(null);
    getContextForQuote(quoteId, { signal: ctrl.signal })
      .then((data) => {
        if (aborted) return;
        setContext(data);
        setState("idle");
      })
      .catch((err) => {
        if (aborted || (err instanceof DOMException && err.name === "AbortError")) {
          return;
        }
        setError(err instanceof Error ? err.message : "Error al cargar el contexto");
        setState("error");
      });
    return () => {
      aborted = true;
      ctrl.abort();
    };
  }, [quoteId]);

  const updateField = useCallback(
    async <K extends keyof ContextData>(key: K, value: ContextData[K]) => {
      const markEdited = () =>
        setContext((prev) =>
          prev ? { ...prev, [key]: { value, origin: "EDITADO", edited: true } } : prev,
        );
      if (key === "project") {
        const text = typeof value === "string" ? value.trim() : "";
        setFieldError(null);
        if (!text) {
          setFieldError("La obra no puede quedar vacía");
          return;
        }
        saveAbortRef.current?.abort();
        const ctrl = new AbortController();
        saveAbortRef.current = ctrl;
        setState("saving");
        try {
          await patchQuoteProject(quoteId, text, { signal: ctrl.signal });
          setContext((prev) =>
            prev ? { ...prev, project: { value: text, origin: "EDITADO", edited: true } } : prev,
          );
          setState("idle");
        } catch (err) {
          if (err instanceof DOMException && err.name === "AbortError") {
            // Reemplazado por una edición posterior: esa se encarga del estado.
            if (saveAbortRef.current !== ctrl) return;
            // Sigue siendo el vigente: fue el timeout de apiFetch.
            setState("idle");
            setFieldError("El guardado tardó demasiado. Reintentá.");
            return;
          }
          setState("idle");
          setFieldError(err instanceof Error ? err.message : "Error al guardar la obra");
        }
        return;
      }
      if (IS_REAL_API) {
        // Cliente, localidad, plazo y anafe se guardan en el presupuesto; el resto
        // de los campos es de edición local. `updateContextForQuote` es del mock y
        // vaciaría el form para un UUID real.
        const persisted =
          key === "cliente" && typeof value === "string" && value.trim()
            ? { client_name: value.trim() }
            : key === "localidad" && typeof value === "string" && value.trim()
              ? { localidad: value.trim() }
              : key === "plazo" && typeof value === "string" && value.trim()
                ? { delivery_days: value.trim() }
                : key === "anafe" && typeof value === "boolean"
                  ? { anafe: value }
                  : key === "material" && typeof value === "string" && value.trim()
                    ? { material: value.trim() }
                    : key === "contacto" && typeof value === "string" && parseContact(value)
                      ? parseContact(value)
                      : null;
        if (!persisted) {
          // Tipología, tipo de obra, pileta, zócalo y frentín no tienen columna propia: se guardan como una
          // línea en las notas del presupuesto, para que la corrección no se pierda.
          const noteLabel = NOTE_LABELS[key as string];
          if (noteLabel && value !== null && value !== undefined) {
            try {
              await saveContextNote(quoteId, noteLabel, String(value));
            } catch (err) {
              setFieldError(err instanceof Error ? err.message : "No se pudo guardar el cambio");
              return;
            }
          }
          markEdited();
          return;
        }
        setFieldError(null);
        saveAbortRef.current?.abort();
        const ctrl = new AbortController();
        saveAbortRef.current = ctrl;
        setState("saving");
        try {
          await patchQuoteFields(quoteId, persisted, { signal: ctrl.signal });
          markEdited();
          setState("idle");
        } catch (err) {
          if (err instanceof DOMException && err.name === "AbortError") {
            if (saveAbortRef.current !== ctrl) return;
            setState("idle");
            setFieldError("El guardado tardó demasiado. Reintentá.");
            return;
          }
          setState("idle");
          setFieldError(err instanceof Error ? err.message : "No se pudo guardar el cambio");
        }
        return;
      }
      saveAbortRef.current?.abort();
      const ctrl = new AbortController();
      saveAbortRef.current = ctrl;
      setState("saving");
      setError(null);
      try {
        const updated = await updateContextForQuote(
          quoteId,
          { [key]: value } as Partial<ContextData>,
          { signal: ctrl.signal },
        );
        setContext(updated);
        setState("idle");
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Error al guardar");
        setState("error");
      }
    },
    [quoteId],
  );

  const campos = context ? Object.entries(context).filter(([k]) => k !== "ambientes").map(([, f]) => f as { edited?: boolean }) : [];
  const isDirty = campos.some((f) => f.edited === true);
  const editedCount = campos.filter((f) => f.edited === true).length;

  return { context, state, error, fieldError, updateField, isDirty, editedCount };
}
