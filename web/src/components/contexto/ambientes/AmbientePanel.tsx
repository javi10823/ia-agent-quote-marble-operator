"use client";

import type { AmbienteVM } from "@/lib/api/adapters/pedido-from-api";
import type { usePedido } from "@/lib/hooks/usePedido";
import { FilaDuda } from "./FilaDuda";
import { MaterialesAmbiente } from "./MaterialesAmbiente";
import { PiezasAmbiente } from "./PiezasAmbiente";

type Pedido = ReturnType<typeof usePedido>;

interface Props {
  ambiente: AmbienteVM;
  total: number;
  anterior: AmbienteVM | null;
  p: Pedido;
}

/** Un ambiente: Piezas, Materiales y Dudas. */
export function AmbientePanel({ ambiente, total, anterior, p }: Props) {
  const pend = ambiente.pendientes;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }} data-testid="ambiente-panel" data-ambiente={ambiente.clave}>
      <div className="pa-head">
        <h2 style={{ margin: 0, fontSize: 20, fontWeight: 500 }}>{ambiente.etiqueta}</h2>
        <span className="pa-sub" style={{ fontSize: 13 }}>
          Ambiente {ambiente.num} de {total}
        </span>
      </div>

      <PiezasAmbiente ambiente={ambiente} cargarMedida={p.cargarMedida} />

      <MaterialesAmbiente
        ambiente={ambiente}
        anterior={anterior}
        agregarMaterial={p.agregarMaterial}
        elegirMaterial={p.elegirMaterial}
        quitarMaterial={p.quitarMaterial}
      />

      {(ambiente.bordeSinMedida || ambiente.otrosFaltantes.length > 0) && (
        <div role="status" className="pa-warn" style={{ fontSize: 13 }} data-testid="faltantes-backend">
          {ambiente.bordeSinMedida && (
            <div data-testid="falta-medida-borde">
              Falta la medida de una mesada para calcular los metros del borde. Cargala en Piezas.
            </div>
          )}
          {ambiente.otrosFaltantes.map((f) => (
            <div key={`${f.code}|${f.campo ?? ""}`}>{f.mensaje}</div>
          ))}
        </div>
      )}

      <section className="pa-card" data-testid="dudas" aria-label="Dudas" style={{ gap: 2 }}>
        <div className="pa-head" style={{ paddingBottom: 4 }}>
          <h3>Dudas</h3>
          <span className={`pa-sub ${pend ? "pa-warn" : "pa-ok"}`} data-testid="dudas-estado">
            {pend ? `${pend} por resolver` : "todo respondido"}
          </span>
        </div>
        {ambiente.dudas.length === 0 && <div className="pa-row pa-sub">Este ambiente no tiene dudas.</div>}
        {ambiente.dudas.map((d) => (
          <FilaDuda key={d.id} duda={d} onElegir={(v) => p.responder(ambiente.clave, d.servicio, v)} />
        ))}
      </section>
    </div>
  );
}
