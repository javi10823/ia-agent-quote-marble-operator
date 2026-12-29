/**
 * Corrección a mano del cálculo (paso 4): eliminar una línea, cambiar su precio o su cantidad.
 * Los totales los recalcula el backend por código; acá solo se muestran. Cada línea editada queda
 * marcada ("editada" + valor calculado original) y se puede deshacer. Tras cada corrección se
 * pregunta el motivo con un clic (mismo patrón que el despiece; se puede omitir).
 */
"use client";

import { useState } from "react";
import {
  editCalculationLine,
  restoreCalculationLine,
  sendDespieceFeedback,
  type CalcLineAction,
  type CalculationResult,
} from "@/lib/api";
import type { CalcLine } from "@/lib/api/types";
import { calcEditErrorMessage, changedValue, editedCount, formatLineMoney, formatNumberAr } from "@/lib/calcEdit";
import type { CorrectionAction } from "@/lib/despieceReasons";
import { CorrectionReason } from "@/components/despiece/CorrectionReason";

interface Props {
  quoteId: string;
  lines: CalcLine[];
  onChange: (next: CalculationResult) => void;
}

interface Pending {
  action: CorrectionAction;
  line: CalcLine;
  after: Record<string, unknown> | null;
}

const SECTION_LABEL: Record<CalcLine["section"], string> = {
  material: "Material",
  sobrante: "Sobrante",
  mo: "Mano de obra",
  flete: "Flete",
  pileta: "Pileta",
};

const snap = (l: CalcLine) => ({ qty: l.qty, unitPrice: l.unitPrice, total: l.total });

export function CalcLinesEditor({ quoteId, lines, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const nEdited = editedCount(lines);

  async function run(line: CalcLine, action: CalcLineAction, value?: number) {
    setBusy(true);
    setError(null);
    try {
      const next = await editCalculationLine(quoteId, line.key, action, value);
      onChange(next);
      const updated = next.lines?.find((l) => l.key === line.key);
      setPending({
        action: action === "delete" ? "calc_delete" : "calc_edit",
        line,
        after: action === "delete" ? null : updated ? snap(updated) : null,
      });
    } catch (e) {
      setError(calcEditErrorMessage(e, "No pude guardar la corrección. Probá de nuevo."));
    } finally {
      setBusy(false);
    }
  }

  async function restore(key: string) {
    setBusy(true);
    setError(null);
    setPending(null);
    try {
      onChange(await restoreCalculationLine(quoteId, key));
    } catch (e) {
      setError(calcEditErrorMessage(e, "No pude deshacer la corrección. Probá de nuevo."));
    } finally {
      setBusy(false);
    }
  }

  async function submitReason(reason: string) {
    const p = pending;
    setPending(null);
    if (!p) return;
    try {
      await sendDespieceFeedback(quoteId, {
        action: p.action,
        reason,
        piece_id: p.line.key,
        piece_label: p.line.label,
        was_flagged: false,
        before: snap(p.line),
        after: p.after,
      });
    } catch {
      // El motivo es un extra: si falla no se interrumpe el trabajo del operador.
    }
  }

  function commit(line: CalcLine, field: "qty" | "price") {
    const dk = `${line.key}:${field}`;
    const raw = drafts[dk];
    setDrafts(({ [dk]: _omit, ...rest }) => rest);
    if (raw === undefined) return;
    const n = changedValue(raw, field === "qty" ? line.qty : line.unitPrice);
    if (n === null) return;
    // "1.234" se lee como mil doscientos treinta y cuatro: si el salto es enorme, confirmar.
    const current = field === "qty" ? line.qty : line.unitPrice;
    if (current > 0 && n > current * 10 && !window.confirm(`¿Seguro? Pasás de ${formatNumberAr(current)} a ${formatNumberAr(n)}.`)) return;
    void run(line, field === "qty" ? "set_qty" : "set_price", n);
  }

  const input = (line: CalcLine, field: "qty" | "price") => {
    const dk = `${line.key}:${field}`;
    const current = field === "qty" ? line.qty : line.unitPrice;
    return (
      <input
        className="input num"
        inputMode="decimal"
        aria-label={`${field === "qty" ? "Cantidad" : "Precio unitario"} · ${line.label}`}
        data-testid={`calc-line-${field}-${line.key}`}
        disabled={line.deleted}
        // readOnly (no disabled) mientras guarda: un input deshabilitado pierde el foco y se corta el Tab.
        readOnly={busy}
        value={drafts[dk] ?? formatNumberAr(current)}
        onChange={(e) => setDrafts((d) => ({ ...d, [dk]: e.target.value }))}
        onBlur={() => commit(line, field)}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
        }}
      />
    );
  };

  return (
    <section className="calc-section" data-testid="calc-lines-editor">
      <div className="sh">
        <span className="num">✎</span>
        <span className="ttl">Corregir a mano</span>
        {nEdited > 0 && (
          <span className="chip-info" data-testid="calc-edited-count">
            {nEdited} {nEdited === 1 ? "línea editada" : "líneas editadas"}
          </span>
        )}
        <button
          type="button"
          className="btn ghost sm"
          style={{ marginLeft: "auto" }}
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          data-testid="calc-lines-toggle"
        >
          {open ? "Ocultar" : "Editar líneas"}
        </button>
      </div>
      {open && (
        <div className="sb">
          <p className="sub" style={{ margin: "0 0 10px" }}>
            Cambiá un precio o una cantidad, o eliminá una línea. Los totales se recalculan solos.
            Si después cambiás el despiece o las opciones del presupuesto, lo eliminado sigue eliminado, pero los precios y cantidades corregidos se pierden.
          </p>
          {error && (
            <div className="despiece-warning" role="alert" data-testid="calc-lines-error">
              {error}
            </div>
          )}
          {pending && (
            <CorrectionReason
              action={pending.action}
              pieceLabel={pending.line.label}
              onPick={(code) => void submitReason(code)}
              onDismiss={() => setPending(null)}
            />
          )}
          <div className="etable" style={{ gridTemplateColumns: "1fr" }}>
            {lines.map((l) => (
              <div
                key={l.key}
                className={`row-line${l.edited ? " edited" : ""}`}
                data-testid={`calc-line-${l.key}`}
                data-edited={l.edited}
                data-deleted={l.deleted}
                style={{
                  display: "grid",
                  gridTemplateColumns: "minmax(160px,2fr) 110px 130px 150px auto",
                  gap: 10,
                  alignItems: "center",
                  opacity: l.deleted ? 0.55 : 1,
                  borderLeft: l.edited ? "2px solid var(--human)" : undefined,
                  paddingLeft: l.edited ? 8 : undefined,
                }}
              >
                <div className="label-cell" style={l.deleted ? { textDecoration: "line-through" } : undefined}>
                  <span className="sub">{SECTION_LABEL[l.section]}</span> {l.label}
                  {l.edited && (
                    <span className="chip-info" style={{ marginLeft: 6 }} data-testid={`calc-line-badge-${l.key}`}>
                      {l.deleted ? "eliminada" : "editada"}
                    </span>
                  )}
                  {l.edited && (
                    <span className="sub" data-testid={`calc-line-original-${l.key}`}>
                      Calculado: {formatNumberAr(l.original.qty)} {l.qtyUnit} × {formatLineMoney(l.original.unitPrice, l.currency)} ={" "}
                      {formatLineMoney(l.original.total, l.currency)}
                    </span>
                  )}
                </div>
                <div>{input(l, "qty")}</div>
                <div>{input(l, "price")}</div>
                <div className="num total" data-testid={`calc-line-total-${l.key}`}>
                  {l.deleted ? "—" : formatLineMoney(l.total, l.currency)}
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  {l.edited ? (
                    <button
                      type="button"
                      className="btn ghost sm"
                      disabled={busy}
                      onClick={() => void restore(l.key)}
                      data-testid={`calc-line-undo-${l.key}`}
                    >
                      Deshacer
                    </button>
                  ) : null}
                  {!l.deleted && (
                    <button
                      type="button"
                      className="btn ghost sm"
                      disabled={busy}
                      onClick={() => void run(l, "delete")}
                      data-testid={`calc-line-delete-${l.key}`}
                    >
                      Eliminar
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
          {nEdited > 0 && (
            <button
              type="button"
              className="btn ghost sm"
              style={{ marginTop: 10 }}
              disabled={busy}
              onClick={() => void restore("all")}
              data-testid="calc-lines-undo-all"
            >
              Volver todo al valor calculado
            </button>
          )}
        </div>
      )}
    </section>
  );
}
