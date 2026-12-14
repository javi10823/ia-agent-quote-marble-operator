/**
 * «Lo que dicen tus presupuestos»: bloque de SOLO LECTURA dentro de la sección del vigía en Configuración.
 *
 * Muestra, por ambiente, qué rango de m² sugieren los presupuestos buenos (validados o enviados, sin edificios)
 * y cuántos habrían tenido aviso con los rangos de hoy. Solo sugiere: no cambia ninguna configuración.
 * Backend: GET /api/admin/vigia/calibracion (api/app/modules/analytics/vigia_calibracion.py).
 */
"use client";

import { useEffect, useState } from "react";
import { getVigiaCalibracion } from "@/lib/api";
import type { VigiaCalibracion as Calibracion, VigiaRangoM2 } from "@/lib/api/types";

const MESES = [6, 12, 24];

const num = (x: number) => x.toFixed(2).replace(".", ",");
const rango = (r: VigiaRangoM2 | null) => (r ? `${num(r.m2_min)} a ${num(r.m2_max)} m²` : "—");
const pct = (x: number | null) => (x === null ? "—" : `${String(Math.round(x * 10) / 10).replace(".", ",")} %`);

export function VigiaCalibracion() {
  const [meses, setMeses] = useState(12);
  const [data, setData] = useState<Calibracion | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    getVigiaCalibracion(meses)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error desconocido");
      });
    return () => {
      cancelled = true;
    };
  }, [meses]);

  return (
    <div
      data-testid="vigia-calibracion"
      style={{ marginTop: 16, paddingTop: 16, borderTop: "1px solid var(--line, #2a2a2a)", display: "flex", flexDirection: "column", gap: 10 }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <h3 style={{ fontSize: 14, fontWeight: 600, margin: 0, color: "var(--ink)" }}>Lo que dicen tus presupuestos</h3>
        <label style={{ fontSize: 12, color: "var(--ink-mute)", display: "flex", alignItems: "center", gap: 6 }}>
          Últimos
          <select
            data-testid="vigia-calibracion-meses"
            className="input"
            style={{ minHeight: 44 }}
            value={meses}
            onChange={(e) => setMeses(Number(e.target.value))}
          >
            {MESES.map((m) => (
              <option key={m} value={m}>
                {m} meses
              </option>
            ))}
          </select>
        </label>
      </div>
      <p style={{ fontSize: 12, color: "var(--ink-mute)", margin: 0 }}>
        Mira los presupuestos validados o enviados, sin edificios, y te cuenta qué rangos de m² les quedan cómodos. Es solo una
        sugerencia: no cambia nada solo. Si te convence, cargá los números a mano en los campos de arriba.
      </p>

      {error && (
        <div data-testid="vigia-calibracion-error" role="alert" style={{ fontSize: 13, color: "var(--error)" }}>
          No pude traer los datos de tus presupuestos: {error}
        </div>
      )}
      {!error && !data && (
        <div data-testid="vigia-calibracion-loading" style={{ fontSize: 13, color: "var(--ink-mute)" }}>
          Mirando tus presupuestos…
        </div>
      )}

      {data && (
        <>
          <div data-testid="vigia-calibracion-resumen" style={{ fontSize: 12, color: "var(--ink-mute)" }}>
            {data.presupuestos} presupuestos en los últimos {data.meses} meses. La meta es que {String(data.meta_pct_con_aviso).replace(".", ",")} % o
            menos tenga aviso. Solo se sugiere un cambio con {data.minimo} presupuestos o más del ambiente.
          </div>
          <div style={{ overflowX: "auto" }}>
            <table data-testid="vigia-calibracion-tabla" style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead>
                <tr style={{ textAlign: "left", color: "var(--ink-mute)", fontSize: 12 }}>
                  <th style={{ padding: "6px 8px" }}>Ambiente</th>
                  <th style={{ padding: "6px 8px" }}>Presupuestos</th>
                  <th style={{ padding: "6px 8px" }}>Rango de hoy</th>
                  <th style={{ padding: "6px 8px" }}>Rango sugerido</th>
                  <th style={{ padding: "6px 8px" }}>Con aviso hoy</th>
                </tr>
              </thead>
              <tbody>
                {data.ambientes.map((a) => (
                  <tr key={a.ambiente} data-testid={`vigia-calibracion-fila-${a.ambiente}`} style={{ borderTop: "1px solid var(--line, #2a2a2a)" }}>
                    <td style={{ padding: "8px" }}>{a.etiqueta}</td>
                    <td style={{ padding: "8px" }}>{a.n}</td>
                    <td style={{ padding: "8px" }}>{rango(a.rango_actual)}</td>
                    <td style={{ padding: "8px" }} data-testid={`vigia-calibracion-sugerido-${a.ambiente}`}>
                      {a.pocos_datos ? <span style={{ color: "var(--ink-mute)" }}>Pocos datos todavía</span> : a.rango_sugerido ? rango(a.rango_sugerido) : "Sin cambios"}
                    </td>
                    <td style={{ padding: "8px" }}>{pct(a.pct_con_aviso_hoy)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
