/**
 * Hook del dashboard.
 *
 * Coordina:
 *   - load inicial de quotes + contadores de los chips (calculados del listado
 *     real, no de un dataset de ejemplo)
 *   - filtros multi-select por status (Set) + search
 *   - re-fetch cuando cambian filtros
 *   - AbortController por fetch en curso
 *
 * Sprint 4 dashboard-redesign cleanup (lección #63 atacar deuda en el
 * mismo sub-PR): removidos `toggleKpi` + `kpiFilter` state · single
 * consumer era KpiCard que se eliminó. `setOnlyStatus` también removido ·
 * FilterChips ahora es multi-select directo via `toggleStatus`.
 */
"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  listQuotes,
  type DashboardQuote,
  type DashboardStatus,
  type DashboardCounts,
  type ListQuotesFilters,
} from "../api";
import { isWebRequest } from "../webRequests";

export function useDashboard() {
  const [quotes, setQuotes] = useState<DashboardQuote[]>([]);
  const [allQuotes, setAllQuotes] = useState<DashboardQuote[] | null>(null);
  const [statuses, setStatuses] = useState<Set<DashboardStatus>>(new Set());
  const [search, setSearch] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const fetchAbortRef = useRef<AbortController | null>(null);

  // Todo el listado, una sola vez al montar: de acá salen los contadores de los chips y el total.
  // (Antes venían de un dataset de ejemplo: decía 47 con 111 presupuestos reales.)
  useEffect(() => {
    let aborted = false;
    const ctrl = new AbortController();
    listQuotes(undefined, { signal: ctrl.signal })
      .then((data) => {
        if (!aborted) setAllQuotes(data);
      })
      .catch((err) => {
        if (aborted || (err instanceof DOMException && err.name === "AbortError")) return;
        setError(err instanceof Error ? err.message : "Error cargando quotes");
      });
    return () => {
      aborted = true;
      ctrl.abort();
    };
  }, [reloadKey]);

  // Pedidos del chatbot (sin abrir): van a su propia bandeja, no cuentan como presupuestos.
  const requests = useMemo(() => (allQuotes ?? []).filter(isWebRequest), [allQuotes]);

  const counts = useMemo<DashboardCounts | null>(() => {
    if (!allQuotes) return null;
    const real = allQuotes.filter((q) => !isWebRequest(q));
    const c: DashboardCounts = {
      all: real.length, draft: 0, pending: 0, validated: 0, sent: 0, expired: 0, lost: 0,
    };
    for (const q of real) c[q.status] = (c[q.status] ?? 0) + 1;
    return c;
  }, [allQuotes]);

  // Quotes se re-fetchean ante cualquier cambio de filtros
  useEffect(() => {
    fetchAbortRef.current?.abort();
    const ctrl = new AbortController();
    fetchAbortRef.current = ctrl;
    setLoading(true);
    setError(null);

    const filters: ListQuotesFilters = {
      statuses: statuses.size > 0 ? Array.from(statuses) : undefined,
      search: search || undefined,
    };

    listQuotes(filters, { signal: ctrl.signal })
      .then((data) => {
        setQuotes(data.filter((q) => !isWebRequest(q)));
        setLoading(false);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Error cargando quotes");
        setLoading(false);
      });

    return () => ctrl.abort();
  }, [statuses, search, reloadKey]);

  const toggleStatus = useCallback((status: DashboardStatus) => {
    setStatuses((prev) => {
      const next = new Set(prev);
      if (next.has(status)) next.delete(status);
      else next.add(status);
      return next;
    });
  }, []);

  const clearAll = useCallback(() => {
    setStatuses(new Set());
    setSearch("");
  }, []);

  /** True cuando hay al menos 1 filtro activo (chips o search). Usado para
   * mostrar/ocultar el botón "Limpiar". */
  const hasActiveFilters = statuses.size > 0 || search.length > 0;

  return {
    quotes,
    requests,
    counts,
    statuses,
    search,
    loading,
    error,
    hasActiveFilters,
    setSearch,
    toggleStatus,
    clearAll,
    /** Vuelve a leer el listado (por ejemplo después de borrar). */
    reload: () => setReloadKey((k) => k + 1),
  };
}
