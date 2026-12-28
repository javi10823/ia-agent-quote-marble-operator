/**
 * Pestaña «Datos de la IA» de Configuración (SOLO LECTURA).
 *
 * Muestra el semáforo «¿conviene un modelo propio?», qué condición se cumple y cuál no, una tabla por mes,
 * los motivos de corrección más comunes y el link para descargar los casos (sin datos personales).
 * Backend: GET /api/admin/ia-metricas (api/app/modules/quote_engine/ia_metricas.py).
 * La descarga es un link a GET /api/admin/casos/export (la sesión viaja en la cookie, como los PDF).
 */
"use client";

import { useEffect, useState } from "react";
import { getIaMetricas } from "@/lib/api";
import type { IaMetricas } from "@/lib/api/types";
import { absoluteFileUrl } from "@/lib/files";

const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const mesLegible = (clave: string) => {
  const [y, m] = clave.split("-");
  return `${MESES[Number(m) - 1] ?? clave} ${y}`;
};
const dec = (x: number, d = 1) => x.toFixed(d).replace(".", ",");
const pct = (x: number | null) => (x === null ? "—" : `${dec(x)} %`);
const usd = (x: number | null) => (x === null ? "—" : `${dec(x, 2)} USD`);
const MOTIVOS: Record<string, string> = {
  medida_mal_leida: "Medida mal leída",
  pieza_inventada: "Pieza que la IA inventó",
  pieza_faltante: "Pieza que faltaba",
};
const motivoLegible = (k: string) => MOTIVOS[k] ?? k.replace(/_/g, " ");

const ETAPAS: Record<string, string> = {
  enderezar: "Enderezar la imagen",
  transcribir: "Leer las cotas",
  armar_piezas: "Armar las piezas",
  topologia: "Lector por recortes: ambientes",
  recortes: "Lector por recortes: medidas",
  lector: "Lector de respaldo",
  edificio: "Planos de edificio",
};
const FALLAS: Record<string, string> = { tiempo_agotado: "sin respuesta a tiempo", cortada: "respuesta cortada", error: "error" };
const ORIGENES: Record<string, string> = {
  agente: "Chat",
  lectura_plano: "Lectura de planos",
  edificio: "Planos de edificio",
  brief: "Lectura del pedido",
  mail: "Mails",
  gmail: "Gmail",
};

export function DatosIA() {
  const [data, setData] = useState<IaMetricas | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [conPlanos, setConPlanos] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getIaMetricas(6)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error desconocido");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const exportUrl = absoluteFileUrl(`/api/admin/casos/export?planos=${conPlanos ? "si" : "no"}`);
  const celda = { padding: "8px" } as const;

  return (
    <div data-testid="datos-ia" style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {error && (
        <div data-testid="datos-ia-error" role="alert" style={{ fontSize: 13, color: "var(--error)" }}>
          No pude traer los datos de la IA: {error}
        </div>
      )}
      {!error && !data && (
        <div data-testid="datos-ia-loading" style={{ fontSize: 13, color: "var(--ink-mute)" }}>
          Juntando los datos…
        </div>
      )}

      {data && (
        <>
          <section data-testid="datos-ia-semaforo" data-conviene={data.veredicto.conviene ? "si" : "no"} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <span
                aria-hidden="true"
                style={{ width: 16, height: 16, borderRadius: "50%", background: data.veredicto.conviene ? "var(--ok, #2e9e5b)" : "var(--warn, #d9a21b)" }}
              />
              <h3 data-testid="datos-ia-veredicto" style={{ fontSize: 16, fontWeight: 600, margin: 0, color: "var(--ink)" }}>
                {data.veredicto.conviene ? "Vale la pena probar un modelo propio" : "Todavía no conviene"}
              </h3>
            </div>
            <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 6 }}>
              {data.veredicto.condiciones.map((c, i) => (
                <li key={c.nombre} data-testid={`datos-ia-condicion-${i}`} data-cumplida={c.cumplida ? "si" : "no"} style={{ fontSize: 13, color: "var(--ink)" }}>
                  <strong>{c.cumplida ? "✓" : "✗"} {c.nombre}.</strong>{" "}
                  <span style={{ color: "var(--ink-mute)" }}>{c.detalle}</span>
                </li>
              ))}
            </ul>
            <p style={{ fontSize: 12, color: "var(--ink-mute)", margin: 0 }}>
              Conviene cuando hay {data.umbrales.casos_minimos} presupuestos verificados <em>y</em> la IA dejó de mejorar o leer planos
              cuesta mucho más que tener un modelo propio. Los números se cambian en la pestaña «Defaults operativos», sección
              «¿Conviene un modelo propio?».
            </p>
          </section>

          <section style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600, margin: 0, color: "var(--ink)" }}>Mes por mes</h3>
            <div style={{ overflowX: "auto" }}>
              <table data-testid="datos-ia-tabla" style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead>
                  <tr style={{ textAlign: "left", color: "var(--ink-mute)", fontSize: 12 }}>
                    <th style={celda}>Mes</th>
                    <th style={celda}>Presupuestos verificados</th>
                    <th style={celda}>Acumulados</th>
                    <th style={celda}>Piezas corregidas</th>
                    <th style={celda}>Corregidas / inventadas / faltantes</th>
                    <th style={celda}>Costo de IA</th>
                    <th style={celda}>Costo típico por presupuesto</th>
                    <th style={celda}>Minutos hasta el PDF</th>
                    <th style={celda}>Avisos de medidas raras</th>
                  </tr>
                </thead>
                <tbody>
                  {data.meses.map((m) => (
                    <tr key={m.mes} data-testid={`datos-ia-fila-${m.mes}`} style={{ borderTop: "1px solid var(--line, #2a2a2a)" }}>
                      <td style={celda}>{mesLegible(m.mes)}</td>
                      <td style={celda}>{m.casos}</td>
                      <td style={celda}>{m.casos_acumulados}</td>
                      <td style={celda}>
                        {pct(m.pct_corregido)}
                        {!m.mes_valido && m.pct_corregido !== null && (
                          <span style={{ color: "var(--ink-mute)", fontSize: 11 }}> (pocos casos: no cuenta)</span>
                        )}
                      </td>
                      <td style={celda}>{m.tramos_ia && m.corregidas !== undefined ? `${m.corregidas} / ${m.inventadas} / ${m.faltantes}` : "—"}</td>
                      <td style={celda}>{usd(m.costo_ia_usd)}</td>
                      <td style={celda}>{usd(m.costo_mediana_por_presupuesto_usd)}</td>
                      <td style={celda}>{m.mediana_minutos_hasta_pdf === null ? "—" : dec(m.mediana_minutos_hasta_pdf)}</td>
                      <td style={celda}>{m.alertas_vigia_promedio === null ? "—" : dec(m.alertas_vigia_promedio, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p style={{ fontSize: 12, color: "var(--ink-mute)", margin: 0 }}>
              «Piezas corregidas» es el % de tramos que la IA leyó y el operador tuvo que corregir, inventó la IA o faltaban. Un mes
              con menos de {data.umbrales.casos_min_por_mes} presupuestos verificados no cuenta para saber si la IA mejora.
            </p>
          </section>

          <section data-testid="datos-ia-etapas" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600, margin: 0, color: "var(--ink)" }}>Lectura de planos, paso por paso</h3>
            {!data.etapas?.length ? (
              <div style={{ fontSize: 13, color: "var(--ink-mute)" }}>Todavía no hay lecturas medidas.</div>
            ) : (
              <div style={{ overflowX: "auto" }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                  <thead>
                    <tr style={{ textAlign: "left", color: "var(--ink-mute)", fontSize: 12 }}>
                      <th style={celda}>Paso</th>
                      <th style={celda}>Llamadas</th>
                      <th style={celda}>Fallas</th>
                      <th style={celda}>Segundos (típico / máximo)</th>
                      <th style={celda}>Costo</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.etapas.map((e) => (
                      <tr key={e.etapa} data-testid={`datos-ia-etapa-${e.etapa}`} style={{ borderTop: "1px solid var(--line, #2a2a2a)" }}>
                        <td style={celda}>{ETAPAS[e.etapa] ?? e.etapa}</td>
                        <td style={celda}>{e.llamadas}</td>
                        <td style={celda}>
                          {Object.entries(e.fallas).map(([k, n]) => `${n} ${FALLAS[k] ?? k}`).join(", ") || "ninguna"}
                        </td>
                        <td style={celda}>
                          {e.segundos_mediana === null ? "—" : `${dec(e.segundos_mediana)} / ${dec(e.segundos_max ?? 0)}`}
                        </td>
                        <td style={celda}>{usd(e.costo_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {Object.keys(data.costo_por_origen_total ?? {}).length > 0 && (
              <p data-testid="datos-ia-origenes" style={{ fontSize: 12, color: "var(--ink-mute)", margin: 0 }}>
                En qué se fue el gasto de la tabla de arriba:{" "}
                {Object.entries(data.costo_por_origen_total ?? {}).map(([k, v]) => `${ORIGENES[k] ?? k} ${usd(v)}`).join(" · ")}
              </p>
            )}
          </section>

          <section style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <h3 style={{ fontSize: 14, fontWeight: 600, margin: 0, color: "var(--ink)" }}>Motivos más comunes de corrección</h3>
            {Object.keys(data.motivos_total).length === 0 ? (
              <div data-testid="datos-ia-sin-motivos" style={{ fontSize: 13, color: "var(--ink-mute)" }}>
                Todavía no hay correcciones registradas.
              </div>
            ) : (
              <ul data-testid="datos-ia-motivos" style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: "var(--ink)" }}>
                {Object.entries(data.motivos_total).map(([k, n]) => (
                  <li key={k}>
                    {motivoLegible(k)}: {n}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}

      <section data-testid="datos-ia-descarga" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <h3 style={{ fontSize: 14, fontWeight: 600, margin: 0, color: "var(--ink)" }}>Llevarte los datos</h3>
        <div>
          <a
            href={exportUrl}
            data-testid="datos-ia-descargar"
            className="btn primary"
            style={{ minHeight: 44, display: "inline-flex", alignItems: "center", textDecoration: "none" }}
          >
            Descargar datos (anonimizados)
          </a>
        </div>
        <label style={{ display: "flex", alignItems: "center", gap: 8, minHeight: 44, fontSize: 13, color: "var(--ink)" }}>
          <input
            type="checkbox"
            data-testid="datos-ia-con-planos"
            checked={conPlanos}
            onChange={(e) => setConPlanos(e.target.checked)}
            style={{ width: 20, height: 20 }}
          />
          Incluir planos (solo uso interno)
        </label>
      </section>
    </div>
  );
}
