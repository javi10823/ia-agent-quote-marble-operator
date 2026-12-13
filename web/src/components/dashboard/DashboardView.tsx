/**
 * Container del dashboard · Sprint 4 dashboard-redesign (sub-PR 22.1.b).
 *
 * Rediseño según 5 decisiones Javi:
 *   1. Filter chips multi-select (multiple chips activos simultáneo)
 *   2. Buscador responsive (desktop + mobile · antes no había mobile)
 *   3. Header 2 filas: saludo+search+CTA · meta count debajo
 *   4. KPIs PERMANENTES fuera (KpiCard eliminado · sub-PR cleanup paralelo)
 *   5. Columnas tabla mantenidas (sin cambios a QuoteTable)
 *
 * Cambios estructurales vs Sprint 2.5:
 *   - Single layout responsive (NO dual render `.dashboard-mobile` + `.dashboard-desktop`)
 *     · cambio de pixel breakpoint via CSS in globals.css (≤767 mobile)
 *   - Search en HEADER (antes en aside lateral)
 *   - Filter chips bajo header (antes checkbox vertical en aside)
 *   - Tabla full-width (antes grid 220px + 1fr con aside)
 *   - "Limpiar" condicional (solo cuando hay filtros activos · `hasActiveFilters`)
 *   - Mobile lista de cards usa el MISMO QuoteListItem que antes
 *
 * CSS scope:
 *   - operator-shared.css: INTACTO estricto (0 cambios)
 *   - globals.css: +6 LOC media query para responsive del nuevo layout
 *   - Clases reusadas: `.mfilter-chips`, `.mfilter-chip.active`, `.quote-table`,
 *     `.btn.primary`, `.btn.ghost.sm`, `.eyebrow`, `.font-serif`, `.font-mono`
 */
"use client";

import Link from "next/link";
import { useState } from "react";
import { IS_REAL_API, deleteQuotes } from "@/lib/api";
import { useDashboard } from "@/lib/hooks/useDashboard";
import { GmailConnect } from "@/components/gmail/GmailConnect";
import { GmailInbox } from "@/components/gmail/GmailInbox";
import { FilterChips } from "./FilterChips";
import { QuoteListItem } from "./QuoteListItem";
import { QuoteTable } from "./QuoteTable";
import { agruparPorClienteYFecha, formatActivity } from "./format";
import { WebRequestsInbox } from "./WebRequestsInbox";

export function DashboardView() {
  const {
    quotes,
    requests,
    counts: realCounts,
    statuses,
    search,
    loading,
    error,
    hasActiveFilters,
    setSearch,
    toggleStatus,
    clearAll,
    reload,
  } = useDashboard();

  // Borrar presupuestos desde la pantalla: «Seleccionar» → casillas → «Borrar» → confirmación.
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteMsg, setDeleteMsg] = useState<string | null>(null);

  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () =>
    setSelected((prev) =>
      quotes.every((q) => prev.has(q.id)) ? new Set() : new Set(quotes.map((q) => q.id)),
    );
  const stopSelecting = () => {
    setSelecting(false);
    setSelected(new Set());
    setConfirming(false);
  };
  async function confirmDelete() {
    setDeleting(true);
    const { deleted, failed } = await deleteQuotes(Array.from(selected));
    setDeleting(false);
    setDeleteMsg(
      failed.length
        ? `Se borraron ${deleted}; ${failed.length} no se pudieron borrar. Probá de nuevo.`
        : `Listo: se borraron ${deleted} presupuesto${deleted === 1 ? "" : "s"}.`,
    );
    stopSelecting();
    reload();
  }
  const selection = selecting
    ? { selected, onToggle: toggleOne, onToggleAll: toggleAll }
    : undefined;

  if (error) {
    return (
      <section style={{ padding: "32px 24px" }} data-testid="dashboard-error">
        <p style={{ color: "var(--error)" }}>{error}</p>
      </section>
    );
  }

  // Counts seguros para los chips mientras KPIs cargan (evita layout shift)
  const counts = realCounts ?? {
    all: 0,
    draft: 0,
    pending: 0,
    validated: 0,
    sent: 0,
    expired: 0,
    lost: 0,
  };

  return (
    <section data-testid="dashboard" className="dashboard-v2">
      {/* ─────── HEADER · 2 filas ─────── */}
      <header className="dashboard-head" data-testid="dashboard-head">
        {/* Fila 1: saludo · buscador · CTA */}
        <div className="row-greet-actions">
          <div className="dh-greet">
            <div className="eyebrow">Presupuestos</div>
            <h1
              className="font-serif"
              style={{
                fontStyle: "italic",
                fontSize: 28,
                margin: "4px 0 0",
                letterSpacing: "-0.3px",
              }}
            >
              Hola Javi
            </h1>
          </div>
          <div className="dh-actions">
            <input
              type="search"
              placeholder="Buscar cliente…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              data-testid="search-input"
              className="dh-search"
            />
            <Link href="/quotes/new" className="btn primary" data-testid="cta-new-quote">
              + Nuevo presupuesto
            </Link>
          </div>
        </div>
        {/* Fila 2: meta count */}
        {realCounts && (
          <div
            className="dh-meta"
            data-testid="dashboard-meta"
            style={{
              color: "var(--ink-soft)",
              fontSize: 13,
              marginTop: 8,
            }}
          >
            Tenés <strong>{counts.all}</strong> presupuesto
            {counts.all === 1 ? "" : "s"} · ordenados por última actividad ↓
          </div>
        )}
      </header>

      <WebRequestsInbox requests={requests} onChanged={reload} />
      <GmailInbox />

      {/* ─────── FILTRO chips + Limpiar ─────── */}
      <div className="dashboard-filterbar" data-testid="dashboard-filterbar">
        <FilterChips counts={counts} active={statuses} onToggle={toggleStatus} />
        {hasActiveFilters && (
          <button
            type="button"
            className="btn ghost sm"
            onClick={clearAll}
            data-testid="clear-filters"
            style={{ marginLeft: 8, flexShrink: 0 }}
          >
            Limpiar
          </button>
        )}
      </div>

      {/* ─────── Results count ─────── */}
      <div
        className="dashboard-results-meta"
        style={{
          padding: "12px var(--dash-px, 24px) 8px",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          fontSize: 12,
          color: "var(--ink-mute)",
        }}
      >
        <div data-testid="results-count">
          <strong style={{ color: "var(--ink)", fontWeight: 500 }}>{quotes.length}</strong>{" "}
          resultado{quotes.length === 1 ? "" : "s"}
        </div>
        {IS_REAL_API && quotes.length > 0 && (
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {selecting && (
              <button
                type="button"
                className="btn ghost sm"
                onClick={toggleAll}
                data-testid="select-all-btn"
              >
                {quotes.every((q) => selected.has(q.id)) ? "Quitar todos" : "Seleccionar todos"}
              </button>
            )}
            <button
              type="button"
              className="btn ghost sm"
              onClick={() => (selecting ? stopSelecting() : setSelecting(true))}
              data-testid="toggle-select"
            >
              {selecting ? "Cancelar" : "Seleccionar para borrar"}
            </button>
          </div>
        )}
      </div>

      {deleteMsg && (
        <div
          role="status"
          data-testid="delete-msg"
          style={{ padding: "0 var(--dash-px, 24px) 8px", fontSize: 13, color: "var(--ink-soft)" }}
        >
          {deleteMsg}
        </div>
      )}

      {selecting && (
        <div
          data-testid="delete-bar"
          style={{
            margin: "0 var(--dash-px, 24px) 12px",
            padding: "12px 14px",
            border: "1px solid var(--line)",
            borderRadius: 10,
            background: "var(--surface)",
            display: "flex",
            flexWrap: "wrap",
            gap: 10,
            alignItems: "center",
          }}
        >
          {!confirming ? (
            <>
              <span style={{ fontSize: 13, flex: 1, minWidth: 180 }}>
                {selected.size === 0
                  ? "Tocá los presupuestos que querés borrar."
                  : `${selected.size} seleccionado${selected.size === 1 ? "" : "s"}`}
              </span>
              <button
                type="button"
                className="btn primary"
                disabled={selected.size === 0}
                onClick={() => setConfirming(true)}
                data-testid="delete-selected"
              >
                Borrar ({selected.size})
              </button>
            </>
          ) : (
            <>
              <span
                style={{ fontSize: 13, flex: 1, minWidth: 220 }}
                data-testid="delete-confirm-text"
              >
                ¿Borrar {selected.size} presupuesto{selected.size === 1 ? "" : "s"}? Si alguno tiene
                otros materiales de la misma obra, también se borran. No se puede deshacer. Los
                archivos de Drive no se tocan.
              </span>
              <button
                type="button"
                className="btn ghost"
                onClick={() => setConfirming(false)}
                disabled={deleting}
              >
                No, volver
              </button>
              <button
                type="button"
                className="btn primary"
                onClick={confirmDelete}
                disabled={deleting}
                data-testid="delete-confirm"
              >
                {deleting ? "Borrando…" : "Sí, borrar"}
              </button>
            </>
          )}
        </div>
      )}

      {/* ─────── DESKTOP table · MOBILE cards ─────── */}
      <div className="dashboard-list-desktop" data-testid="dashboard-list-desktop">
        <QuoteTable quotes={quotes} loading={loading} selection={selection} />
      </div>
      <div className="dashboard-list-mobile" data-testid="dashboard-list-mobile">
        {loading && quotes.length === 0 && (
          <div style={{ padding: 16 }}>
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="skel long" style={{ marginBottom: 12 }} />
            ))}
          </div>
        )}
        {!loading && quotes.length === 0 && (
          <p
            className="font-mono"
            style={{
              padding: 24,
              textAlign: "center",
              color: "var(--ink-mute)",
              fontSize: 12,
            }}
            data-testid="mobile-empty"
          >
            No hay presupuestos que cumplan con los filtros.
          </p>
        )}
        {agruparPorClienteYFecha(quotes).map((g) => (
          <div key={g.key}>
            {g.items.length > 1 && (
              <div
                data-testid="quote-group-head"
                className="font-mono"
                style={{ padding: "12px 16px 4px", fontSize: 11, color: "var(--ink-soft)" }}
              >
                <strong style={{ color: "var(--ink)" }}>{g.client}</strong> · {g.items.length}{" "}
                presupuestos · {formatActivity(g.days)}
              </div>
            )}
            {g.items.map((q) => (
              <QuoteListItem
                key={q.id}
                quote={q}
                selecting={
                  selecting
                    ? { checked: selected.has(q.id), onToggle: () => toggleOne(q.id) }
                    : undefined
                }
              />
            ))}
          </div>
        ))}
      </div>

      {/* Estado de Gmail: configuración, no urgencia → al pie. */}
      <footer className="dashboard-foot" data-testid="dashboard-foot">
        <GmailConnect />
      </footer>
    </section>
  );
}
