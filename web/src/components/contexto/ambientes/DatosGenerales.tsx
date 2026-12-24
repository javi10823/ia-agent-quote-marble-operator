"use client";

import { useState } from "react";
import { parseContact } from "@/lib/contactParse";
import type { PedidoVM } from "@/lib/api/adapters/pedido-from-api";
import type { PedidoPatchInput } from "@/lib/api";
import type { usePedido } from "@/lib/hooks/usePedido";

interface CampoProps {
  etiqueta: string;
  testid: string;
  valor: string | null;
  vacio?: boolean;
  nota?: string;
  onGuardar: (texto: string) => void;
}

function Campo({ etiqueta, testid, valor, vacio, nota, onGuardar }: CampoProps) {
  const [editando, setEditando] = useState(false);
  const [texto, setTexto] = useState("");
  const sinDato = vacio ?? !valor;

  function cerrar(guardar: boolean) {
    setEditando(false);
    const t = texto.trim();
    if (guardar && t && t !== (valor ?? "")) onGuardar(t);
  }

  return (
    <div className="pa-dato" data-testid={`dato-${testid}`}>
      <span>{etiqueta}</span>
      {editando ? (
        <input
          className="pa-input"
          autoFocus
          aria-label={etiqueta}
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
          onBlur={() => cerrar(true)}
          onKeyDown={(e) => {
            if (e.key === "Enter") cerrar(true);
            if (e.key === "Escape") cerrar(false);
          }}
        />
      ) : (
        <button
          type="button"
          className="pa-dato-btn"
          data-testid={`dato-${testid}-valor`}
          aria-label={`Editar ${etiqueta}`}
          onClick={() => {
            setTexto(valor ?? "");
            setEditando(true);
          }}
        >
          {sinDato ? <span className="pa-warn">Sin dato · completar</span> : valor}
        </button>
      )}
      {nota && <span className="pa-sub" style={{ fontSize: 11 }} data-testid={`dato-${testid}-nota`}>{nota}</span>}
    </div>
  );
}

const ORIGEN_OBRA = {
  brief: "del brief",
  editado: "editada a mano",
  plano: "leída del plano",
  cliente_localidad: "el brief no la nombra: cliente + localidad",
} as const;

interface Props {
  datos: PedidoVM["datos"];
  guardarDatos: ReturnType<typeof usePedido>["guardarDatos"];
}

/** Datos que valen para todos los ambientes. Se editan tocando cada uno; se guardan al salir del campo. */
export function DatosGenerales({ datos, guardarDatos }: Props) {
  const guardar = (d: NonNullable<PedidoPatchInput["datos"]>) => void guardarDatos(d);
  return (
    <section className="pa-card" style={{ padding: "18px 22px", gap: 14 }} data-testid="datos-generales" aria-label="Datos generales">
      <div className="pa-head">
        <h2 style={{ margin: 0, fontSize: 15, fontWeight: 500 }}>Datos generales del presupuesto</h2>
        <span className="pa-sub">valen para todos los ambientes</span>
      </div>
      <div className="pa-datos">
        <Campo etiqueta="Cliente" testid="cliente" valor={datos.cliente} nota={datos.clienteDelPlano ? "leído del plano" : undefined} onGuardar={(t) => guardar({ cliente: t })} />
        <Campo
          etiqueta="Contacto"
          testid="contacto"
          valor={datos.contacto}
          onGuardar={(t) => {
            const c = parseContact(t);
            if (c) guardar({ ...(c.client_phone ? { telefono: c.client_phone } : {}), ...(c.client_email ? { email: c.client_email } : {}) });
          }}
        />
        <Campo etiqueta="Localidad" testid="localidad" valor={datos.localidad} nota={datos.localidadPorDefecto ? "por defecto: revisala" : undefined} onGuardar={(t) => guardar({ localidad: t })} />
        <Campo etiqueta="Plazo" testid="plazo" valor={datos.plazo} onGuardar={(t) => guardar({ plazo: t })} />
        <Campo
          etiqueta="Obra (título del PDF)"
          testid="obra"
          valor={datos.obra || null}
          nota={ORIGEN_OBRA[datos.obraOrigen]}
          onGuardar={(t) => guardar({ obra: t })}
        />
      </div>
    </section>
  );
}
