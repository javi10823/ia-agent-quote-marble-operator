"use client";

import { useState } from "react";
import type { AmbienteVM, PiezaVM } from "@/lib/api/adapters/pedido-from-api";
import type { usePedido } from "@/lib/hooks/usePedido";

/** «1,40» o «1.4» (metros) → milímetros. null si no es un número mayor que cero. */
export function metrosAMm(texto: string): number | null {
  const n = Number(texto.trim().replace(",", "."));
  if (!Number.isFinite(n) || n <= 0) return null;
  return Math.round(n * 1000);
}

function FormMedida({
  pieza,
  onGuardar,
  onCancelar,
}: {
  pieza: PiezaVM;
  onGuardar: (largoMm: number, anchoMm: number) => Promise<void>;
  onCancelar: () => void;
}) {
  const [largo, setLargo] = useState("");
  const [ancho, setAncho] = useState("");
  const [guardando, setGuardando] = useState(false);
  const l = metrosAMm(largo);
  const a = metrosAMm(ancho);
  return (
    <form
      data-testid="form-medida"
      style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", padding: "0 0 10px" }}
      onSubmit={async (e) => {
        e.preventDefault();
        if (!l || !a) return;
        setGuardando(true);
        await onGuardar(l, a);
        setGuardando(false);
      }}
    >
      <input
        className="pa-input"
        style={{ width: 110 }}
        inputMode="decimal"
        placeholder="Largo (m)"
        aria-label={`Largo de ${pieza.descripcion} en metros`}
        value={largo}
        onChange={(e) => setLargo(e.target.value)}
      />
      <span aria-hidden="true">×</span>
      <input
        className="pa-input"
        style={{ width: 110 }}
        inputMode="decimal"
        placeholder="Ancho (m)"
        aria-label={`Ancho de ${pieza.descripcion} en metros`}
        value={ancho}
        onChange={(e) => setAncho(e.target.value)}
      />
      <button type="submit" className="pa-btn is-on" disabled={!l || !a || guardando}>
        Guardar medida
      </button>
      <button type="button" className="pa-btn" onClick={onCancelar}>
        Cancelar
      </button>
    </form>
  );
}

interface Props {
  ambiente: AmbienteVM;
  cargarMedida: ReturnType<typeof usePedido>["cargarMedida"];
}

export function PiezasAmbiente({ ambiente, cargarMedida }: Props) {
  const [abierta, setAbierta] = useState<string | null>(null);
  return (
    <section className="pa-card" data-testid="piezas" aria-label="Piezas" style={{ gap: 4 }}>
      <div className="pa-head">
        <h3>Piezas</h3>
        <span className="pa-sub">del brief · se ajustan en el despiece</span>
      </div>
      {ambiente.piezas.length === 0 && <div className="pa-row pa-sub">No hay piezas cargadas para este ambiente.</div>}
      {ambiente.piezas.map((p) => (
        <div key={p.descripcion} data-testid="pieza" data-falta={p.faltaMedida ? "true" : "false"}>
          <div className="pa-row">
            <span>{p.descripcion}</span>
            {p.faltaMedida ? (
              <span style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span className="pa-mono pa-warn">Falta la medida</span>
                {abierta !== p.descripcion && (
                  <button
                    type="button"
                    className="pa-btn"
                    data-testid="cargar-medida"
                    onClick={() => setAbierta(p.descripcion)}
                  >
                    Cargar medida
                  </button>
                )}
              </span>
            ) : (
              <span className="pa-mono">{p.medida ?? "—"}</span>
            )}
          </div>
          {p.faltaMedida && abierta === p.descripcion && (
            <FormMedida
              pieza={p}
              onCancelar={() => setAbierta(null)}
              onGuardar={async (largo_mm, ancho_mm) => {
                const r = await cargarMedida(ambiente.clave, { descripcion: p.descripcion, largo_mm, ancho_mm });
                if (r.ok) setAbierta(null);
              }}
            />
          )}
        </div>
      ))}
    </section>
  );
}
