/**
 * Opciones del presupuesto entero: pileta (tipo, modelo, cantidad), anafe, tomas de corriente,
 * regrueso y colocación. Se guardan y el servidor recalcula por código. En celular es una hoja
 * que sube desde abajo.
 */
"use client";

import { useEffect, useMemo, useState } from "react";
import {
  getQuoteOptions,
  patchQuoteOptions,
  type QuoteOptions,
  type QuoteOptionsResponse,
} from "@/lib/api";
import { notifyQuoteChanged } from "@/lib/quoteEvents";

interface Props {
  quoteId: string;
  onSaved: () => void;
}

const PILETA_TIPOS: Array<{ value: string; label: string }> = [
  { value: "", label: "Sin pileta" },
  { value: "empotrada_johnson", label: "Empotrada Johnson (la vendemos)" },
  { value: "empotrada_cliente", label: "Empotrada del cliente (solo agujero)" },
  { value: "apoyo", label: "De apoyo (solo agujero)" },
  { value: "integrada_recta", label: "Integrada recta (la arma el taller)" },
  { value: "integrada_a45", label: "Integrada a 45 (la arma el taller)" },
  { value: "integrada_desague_oculto", label: "Integrada desagüe oculto (la arma el taller)" },
];

export function OpcionesPresupuesto({ quoteId, onSaved }: Props) {
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState<QuoteOptionsResponse | null>(null);
  const [form, setForm] = useState<QuoteOptions | null>(null);
  const [sku, setSku] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setError(null);
    getQuoteOptions(quoteId)
      .then((r) => {
        if (!alive) return;
        setInfo(r);
        setForm(r.options);
        const current = r.options?.pileta_modelo?.toUpperCase();
        setSku(r.pileta_modelos.find((m) => m.name.toUpperCase() === current)?.sku ?? "");
      })
      .catch((e) => alive && setError(e instanceof Error ? e.message : "No se pudieron cargar las opciones."));
    return () => {
      alive = false;
    };
  }, [open, quoteId]);

  const initial = info?.options ?? null;
  const changes = useMemo(() => {
    if (!form || !initial) return {};
    const out: Record<string, unknown> = {};
    if ((form.pileta ?? "") !== (initial.pileta ?? "")) {
      out.pileta = form.pileta ?? "";
      if (form.pileta === "empotrada_johnson") out.pileta_sku = sku;
      if (form.pileta) out.pileta_qty = form.pileta_qty || 1;
    } else if (form.pileta === "empotrada_johnson") {
      const cur = info?.pileta_modelos.find((m) => m.name.toUpperCase() === (initial.pileta_modelo ?? "").toUpperCase())?.sku ?? "";
      if (sku && sku !== cur) {
        out.pileta = "empotrada_johnson";
        out.pileta_sku = sku;
        out.pileta_qty = form.pileta_qty || 1;
      } else if (form.pileta_qty !== initial.pileta_qty) {
        out.pileta_qty = form.pileta_qty;
      }
    } else if (form.pileta && form.pileta_qty !== initial.pileta_qty) {
      out.pileta_qty = form.pileta_qty;
    }
    if (form.anafe !== initial.anafe) out.anafe = form.anafe;
    if (form.tomas_qty !== initial.tomas_qty) out.tomas_qty = form.tomas_qty;
    if (form.regrueso_ml !== initial.regrueso_ml) out.regrueso_ml = form.regrueso_ml;
    if (form.colocacion !== initial.colocacion) out.colocacion = form.colocacion;
    return out;
  }, [form, initial, sku, info]);

  const dirty = Object.keys(changes).length > 0;

  async function save() {
    if (!dirty) return;
    setBusy(true);
    setError(null);
    try {
      await patchQuoteOptions(quoteId, changes);
      setOpen(false);
      onSaved();
      notifyQuoteChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudieron guardar las opciones.");
    } finally {
      setBusy(false);
    }
  }

  const set = <K extends keyof QuoteOptions>(k: K, v: QuoteOptions[K]) =>
    setForm((f) => (f ? { ...f, [k]: v } : f));

  return (
    <>
      <button
        type="button"
        className="btn ghost sm"
        data-testid="open-options"
        onClick={() => setOpen(true)}
      >
        Opciones del presupuesto
      </button>
      {open && (
        <div className="opts-backdrop" role="presentation" onClick={() => !busy && setOpen(false)}>
          <section
            className="opts-sheet"
            role="dialog"
            aria-modal="true"
            aria-label="Opciones del presupuesto"
            data-testid="options-sheet"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="opts-grip" aria-hidden="true" />
            <div className="opts-head">
              <h2>Opciones del presupuesto</h2>
              <button type="button" className="opts-x" aria-label="Cerrar" onClick={() => setOpen(false)}>
                ✕
              </button>
            </div>

            {!form && !error && <p className="opts-muted">Cargando…</p>}
            {info && !info.calculated && (
              <p className="opts-muted">Todavía no hay un cálculo: confirmá el despiece primero.</p>
            )}

            {form && info?.calculated && (
              <div className="opts-body">
                <label className="opts-field">
                  <span>Pileta</span>
                  <select
                    value={form.pileta ?? ""}
                    onChange={(e) => set("pileta", e.target.value || null)}
                    data-testid="opt-pileta"
                  >
                    {PILETA_TIPOS.map((t) => (
                      <option key={t.value} value={t.value}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                </label>

                {form.pileta === "empotrada_johnson" && (
                  <label className="opts-field">
                    <span>Modelo</span>
                    <select value={sku} onChange={(e) => setSku(e.target.value)} data-testid="opt-modelo">
                      <option value="">Elegí un modelo…</option>
                      {info.pileta_modelos.map((m) => (
                        <option key={m.sku} value={m.sku}>
                          {m.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                {form.pileta && (
                  <label className="opts-field">
                    <span>Cantidad de piletas</span>
                    <input
                      type="number"
                      inputMode="numeric"
                      min={1}
                      value={form.pileta_qty}
                      onChange={(e) => set("pileta_qty", Math.max(1, parseInt(e.target.value || "1", 10)))}
                      data-testid="opt-pileta-qty"
                    />
                  </label>
                )}

                <label className="opts-check">
                  <input type="checkbox" checked={form.anafe} onChange={(e) => set("anafe", e.target.checked)} data-testid="opt-anafe" />
                  <span>Agujero de anafe</span>
                </label>
                <label className="opts-check">
                  <input type="checkbox" checked={form.colocacion} onChange={(e) => set("colocacion", e.target.checked)} data-testid="opt-colocacion" />
                  <span>Con colocación</span>
                </label>

                <div className="opts-row">
                  <label className="opts-field">
                    <span>Tomas de corriente</span>
                    <input
                      type="number"
                      inputMode="numeric"
                      min={0}
                      value={form.tomas_qty}
                      onChange={(e) => set("tomas_qty", Math.max(0, parseInt(e.target.value || "0", 10)))}
                      data-testid="opt-tomas"
                    />
                  </label>
                  <label className="opts-field">
                    <span>Regrueso (ml)</span>
                    <input
                      type="number"
                      inputMode="decimal"
                      min={0}
                      step="0.1"
                      value={form.regrueso_ml}
                      onChange={(e) => set("regrueso_ml", Math.max(0, parseFloat(e.target.value || "0")))}
                      data-testid="opt-regrueso"
                    />
                  </label>
                </div>
                <p className="opts-muted">
                  Al guardar se recalcula el presupuesto. Si ya generaste el PDF, hay que generarlo de nuevo.
                </p>
              </div>
            )}

            {error && (
              <p className="opts-error" role="alert" data-testid="options-error">
                {error}
              </p>
            )}

            <div className="opts-actions">
              <button type="button" className="btn ghost" onClick={() => setOpen(false)} disabled={busy}>
                Cancelar
              </button>
              <button
                type="button"
                className="btn primary"
                onClick={save}
                disabled={busy || !dirty}
                data-testid="options-save"
              >
                {busy ? "Recalculando…" : "Guardar y recalcular"}
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
