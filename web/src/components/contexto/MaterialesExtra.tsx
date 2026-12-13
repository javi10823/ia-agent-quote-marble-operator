/**
 * Lista de materiales del Paso 2: el material de este presupuesto + otros para las mismas piezas.
 *
 * Cada material extra genera su propio presupuesto al confirmar. Se elige tocando una sugerencia
 * (los candidatos que Valentina no pudo decidir, o lo que el catálogo ofrece mientras se escribe);
 * lo escrito a mano tiene que existir en el catálogo: nunca se acepta texto libre.
 */
"use client";

import { useEffect, useState } from "react";
import { suggestMaterials } from "@/lib/api";

const MAX_EXTRAS = 4;

interface Props {
  principal: string;
  /** Candidatos del material que Valentina no pudo decidir (para tocar). */
  candidatos: string[];
  extras: string[];
  onChange: (extras: string[]) => void;
}

const norm = (s: string) => s.trim().toLowerCase();

export function MaterialesExtra({ principal, candidatos, extras, onChange }: Props) {
  const [texto, setTexto] = useState("");
  const [sugeridos, setSugeridos] = useState<string[]>([]);

  useEffect(() => {
    if (texto.trim().length < 2) {
      setSugeridos([]);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      suggestMaterials(texto, { signal: ctrl.signal }).then((r) => {
        if (!ctrl.signal.aborted) setSugeridos(r);
      });
    }, 250);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [texto]);

  const yaEsta = (m: string) =>
    norm(m) === norm(principal) || extras.some((e) => norm(e) === norm(m));
  const agregar = (m: string) => {
    if (yaEsta(m) || extras.length >= MAX_EXTRAS) return;
    onChange([...extras, m]);
    setTexto("");
    setSugeridos([]);
  };
  const quitar = (m: string) => onChange(extras.filter((e) => e !== m));
  const rapidos = candidatos.filter((c) => !yaEsta(c));
  const lleno = extras.length >= MAX_EXTRAS;

  return (
    <section data-testid="materiales-extra" style={{ display: "grid", gap: 8 }}>
      <div style={{ fontSize: 13, color: "var(--ink-mute)" }}>
        Cada material extra genera su propio presupuesto con las mismas piezas.
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        {principal && (
          <span className="pill" data-testid="material-principal">
            {principal}
          </span>
        )}
        {extras.map((m) => (
          <span key={m} className="pill" data-testid="material-extra-item">
            {m}{" "}
            <button
              type="button"
              aria-label={`Quitar ${m}`}
              data-testid="material-extra-quitar"
              onClick={() => quitar(m)}
              style={{ minWidth: 24, minHeight: 24 }}
            >
              ✕
            </button>
          </span>
        ))}
      </div>
      {rapidos.length > 0 && !lleno && (
        <div
          role="group"
          aria-label="Materiales parecidos"
          style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
        >
          {rapidos.map((c) => (
            <button
              key={c}
              type="button"
              className="btn"
              style={{ minHeight: 44 }}
              data-testid="material-candidato"
              onClick={() => agregar(c)}
            >
              + {c}
            </button>
          ))}
        </div>
      )}
      {!lleno ? (
        <div style={{ display: "grid", gap: 6 }}>
          <label htmlFor="material-extra-input" style={{ fontSize: 13, color: "var(--ink-mute)" }}>
            Agregar otro material
          </label>
          <input
            id="material-extra-input"
            className="ctx-input"
            type="text"
            data-testid="material-extra-input"
            placeholder="Escribí y elegí del catálogo…"
            value={texto}
            onChange={(e) => setTexto(e.target.value)}
          />
          {sugeridos.filter((s) => !yaEsta(s)).length > 0 && (
            <div
              role="listbox"
              aria-label="Sugerencias del catálogo"
              style={{ display: "flex", gap: 8, flexWrap: "wrap" }}
            >
              {sugeridos
                .filter((s) => !yaEsta(s))
                .map((s) => (
                  <button
                    key={s}
                    type="button"
                    role="option"
                    aria-selected="false"
                    className="btn"
                    style={{ minHeight: 44 }}
                    data-testid="material-sugerido"
                    onClick={() => agregar(s)}
                  >
                    {s}
                  </button>
                ))}
            </div>
          )}
        </div>
      ) : (
        <div style={{ fontSize: 13, color: "var(--ink-mute)" }}>
          Máximo {MAX_EXTRAS} materiales extra.
        </div>
      )}
    </section>
  );
}
