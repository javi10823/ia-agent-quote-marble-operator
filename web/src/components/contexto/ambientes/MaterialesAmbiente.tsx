"use client";

import { useState } from "react";
import { PedidoApiError } from "@/lib/api";
import type { AmbienteVM } from "@/lib/api/adapters/pedido-from-api";
import type { usePedido } from "@/lib/hooks/usePedido";
import { BuscadorMaterial } from "./BuscadorMaterial";

type Acciones = Pick<
  ReturnType<typeof usePedido>,
  "agregarMaterial" | "elegirMaterial" | "quitarMaterial"
>;

interface Props extends Acciones {
  ambiente: AmbienteVM;
  /** Ambiente anterior con materiales propios («Usar los de …»). */
  anterior: AmbienteVM | null;
}

/** Materiales del ambiente: cada uno es un presupuesto aparte, con las piezas del ambiente. */
export function MaterialesAmbiente({ ambiente, anterior, agregarMaterial, elegirMaterial, quitarMaterial }: Props) {
  const [agregando, setAgregando] = useState(false);
  const [aviso, setAviso] = useState<{ mensaje: string; opciones: string[]; para: string | null } | null>(null);

  // La isla (o lo que comparte presupuestos) no tiene materiales propios.
  if (ambiente.comparteCon) {
    return (
      <section className="pa-card" data-testid="materiales" aria-label="Materiales">
        <div className="pa-head">
          <h3>Materiales</h3>
          <span className="pa-sub">son los mismos presupuestos</span>
        </div>
        <div className="pa-mat" data-testid="comparte-con">
          <span style={{ display: "flex", gap: 4 }}>
            {ambiente.letras.map((l) => (
              <span key={l} className="pa-letra">
                {l}
              </span>
            ))}
          </span>
          <span>Mismo presupuesto que {ambiente.comparteCon.etiqueta}</span>
        </div>
      </section>
    );
  }

  const unico = ambiente.presupuestos.length <= 1;

  async function tratar(r: { ok: true } | { ok: false; error: Error }, para: string | null) {
    if (r.ok) {
      setAviso(null);
      return true;
    }
    const e = r.error;
    if (e instanceof PedidoApiError && e.code === "material_no_en_catalogo") {
      const opciones = Array.isArray(e.detail.opciones) ? (e.detail.opciones as string[]) : [];
      setAviso({
        mensaje: opciones.length
          ? "Ese material no está en el catálogo. ¿Será alguno de estos?"
          : "Ese material no está en el catálogo.",
        opciones,
        para,
      });
    } else {
      setAviso({ mensaje: e.message, opciones: [], para });
    }
    return false;
  }

  async function agregar(m: string) {
    if (await tratar(await agregarMaterial(ambiente.clave, { material: m }), null)) setAgregando(false);
  }
  async function elegir(id: string, m: string) {
    await tratar(await elegirMaterial(id, m), id);
  }

  return (
    <section className="pa-card" data-testid="materiales" aria-label="Materiales">
      <div className="pa-head">
        <h3>Materiales</h3>
        <span className="pa-sub">
          {ambiente.sinAgregarMaterial
            ? "un presupuesto por material, según el plano"
            : "cada material es un presupuesto aparte, con estas piezas"}
        </span>
      </div>

      {ambiente.presupuestos.map((p) => {
        const amarillo = p.material_estado !== "ok";
        return (
          <div key={p.id} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div
              className={`pa-mat${amarillo ? " is-warn" : ""}`}
              data-testid={`material-${p.letra}`}
              data-estado={p.material_estado}
            >
              <span className="pa-letra">{p.letra}</span>
              <span style={{ display: "flex", flexDirection: "column", gap: 2, flex: 1, minWidth: 0 }}>
                <span>{p.material ?? "Sin material"}</span>
                {p.nota && <span className={`pa-sub ${amarillo ? "pa-warn" : ""}`}>{p.nota}</span>}
              </span>
              <button
                type="button"
                className="pa-x"
                aria-label={`Quitar material ${p.letra}`}
                data-testid={`quitar-${p.letra}`}
                disabled={unico}
                title={unico ? "Es el único material del ambiente" : undefined}
                onClick={async () => tratar(await quitarMaterial(p.id), null)}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </button>
            </div>
            {amarillo && (
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", paddingLeft: 12 }} data-testid={`elegir-${p.letra}`}>
                {p.opciones_material.map((o) => (
                  <button key={o} type="button" className="pa-btn" onClick={() => elegir(p.id, o)}>
                    Usar {o}
                  </button>
                ))}
                <BuscadorMaterial
                  etiqueta={`Buscar material para ${p.letra}`}
                  placeholder="Buscar otro material…"
                  onElegir={(m) => elegir(p.id, m)}
                />
              </div>
            )}
            {aviso && aviso.para === p.id && (
              <AvisoMaterial aviso={aviso} onElegir={(m) => elegir(p.id, m)} />
            )}
          </div>
        );
      })}

      {!ambiente.sinAgregarMaterial && (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {agregando ? (
            <>
              <BuscadorMaterial etiqueta="Material a agregar" placeholder="Escribí el material…" onElegir={agregar} />
              <button type="button" className="pa-btn" onClick={() => setAgregando(false)}>
                Cancelar
              </button>
            </>
          ) : (
            <button type="button" className="pa-btn is-dashed" data-testid="agregar-material" onClick={() => setAgregando(true)}>
              + Agregar material
            </button>
          )}
          {anterior && (
            <button
              type="button"
              className="pa-btn"
              data-testid="usar-anterior"
              onClick={async () => tratar(await agregarMaterial(ambiente.clave, { copiar_de: anterior.clave }), null)}
            >
              Usar los de {anterior.etiqueta}
            </button>
          )}
        </div>
      )}
      {aviso && aviso.para === null && <AvisoMaterial aviso={aviso} onElegir={agregar} />}
    </section>
  );
}

function AvisoMaterial({
  aviso,
  onElegir,
}: {
  aviso: { mensaje: string; opciones: string[] };
  onElegir: (m: string) => void;
}) {
  return (
    <div role="alert" data-testid="aviso-material" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <span className="pa-warn" style={{ fontSize: 13 }}>
        {aviso.mensaje}
      </span>
      {aviso.opciones.length > 0 && (
        <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {aviso.opciones.map((o) => (
            <button key={o} type="button" className="pa-btn" onClick={() => onElegir(o)}>
              {o}
            </button>
          ))}
        </span>
      )}
    </div>
  );
}
