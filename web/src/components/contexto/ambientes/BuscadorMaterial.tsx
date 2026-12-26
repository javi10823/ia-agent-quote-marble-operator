"use client";

import { useEffect, useState } from "react";
import { suggestMaterials } from "@/lib/api";

interface Props {
  placeholder: string;
  etiqueta: string;
  onElegir: (material: string) => void;
  disabled?: boolean;
}

/** Caja para escribir un material y elegirlo de las sugerencias del catálogo (nunca inventa). */
export function BuscadorMaterial({ placeholder, etiqueta, onElegir, disabled }: Props) {
  const [texto, setTexto] = useState("");
  const [sugerencias, setSugerencias] = useState<string[]>([]);

  useEffect(() => {
    if (texto.trim().length < 2) {
      setSugerencias([]);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      suggestMaterials(texto, { signal: ctrl.signal }).then(setSugerencias, () => setSugerencias([]));
    }, 200);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [texto]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, flex: 1, minWidth: 220 }}>
      <input
        className="pa-input"
        type="text"
        value={texto}
        placeholder={placeholder}
        aria-label={etiqueta}
        disabled={disabled}
        onChange={(e) => setTexto(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && texto.trim()) {
            e.preventDefault();
            onElegir(texto.trim());
          }
        }}
      />
      {sugerencias.length > 0 && (
        <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {sugerencias.map((m) => (
            <button key={m} type="button" className="pa-btn" disabled={disabled} onClick={() => onElegir(m)}>
              {m}
            </button>
          ))}
        </span>
      )}
    </div>
  );
}
