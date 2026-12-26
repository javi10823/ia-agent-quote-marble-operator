/**
 * Configuración · defaults operativos.
 *
 * La pantalla se arma sola con el esquema que declara el backend (GET /api/config/campos):
 * agregar un campo editable es agregar una línea en api/app/modules/config_ui/campos.py.
 * Guarda con PATCH solo las rutas que cambiaron; si el backend rechaza algún valor (422)
 * muestra el mensaje debajo de ese campo.
 *
 * Flujo: cargar esquema + valores → editar draft → Guardar → diff modal (solo si hay cambios)
 * → onConfirm → PATCH → badge "Guardado" 3s.
 *
 * Cero CSS nuevo en operator-shared.css. Scope responsive vive en
 * globals.css bajo `.config-v2`.
 */
"use client";

import { useEffect, useState } from "react";
import { getConfigCampos, saveConfigCampos } from "@/lib/api";
import { ConfigCamposError, type ConfigCampo, type ConfigCampos } from "@/lib/api/types";
import { ConfigDiffModal, type DiffRow } from "./ConfigDiffModal";
import { VigiaCalibracion } from "./VigiaCalibracion";

type Valor = number | string | boolean | string[];
type Valores = Record<string, Valor>; // clave = ruta del campo

const igual = (a: Valor, b: Valor) => JSON.stringify(a) === JSON.stringify(b);
const aLista = (texto: string): string[] => texto.split(",").map((x) => x.trim()).filter(Boolean);

function formatValue(c: ConfigCampo, value: Valor): string {
  if (Array.isArray(value)) return c.tipo === "lineas" ? value.join(" / ") : value.join(", ");
  if (typeof value === "boolean") return value ? "sí" : "no";
  if (c.tipo === "metros") return `${Number(value).toFixed(2)} m`;
  if (c.tipo === "porcentaje") return `${value}%`;
  return String(value);
}

function diffRows(campos: ConfigCampo[], prev: Valores, next: Valores): DiffRow[] {
  return campos
    .filter((c) => !igual(prev[c.ruta], next[c.ruta]))
    .map((c) => ({ label: c.etiqueta, before: formatValue(c, prev[c.ruta]), after: formatValue(c, next[c.ruta]) }));
}

const esNumerico = (c: ConfigCampo) => c.tipo === "numero" || c.tipo === "porcentaje" || c.tipo === "metros";

function fueraDeRango(c: ConfigCampo, value: Valor): boolean {
  if (typeof value !== "number" || !Number.isFinite(value)) return true;
  if (c.minimo !== null && value < c.minimo) return true;
  if (c.maximo !== null && value > c.maximo) return true;
  return false;
}

export function ConfigForm() {
  const [esquema, setEsquema] = useState<ConfigCampos | null>(null);
  const [original, setOriginal] = useState<Valores | null>(null);
  const [draft, setDraft] = useState<Valores | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const [savedBadge, setSavedBadge] = useState(false);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [listaTexto, setListaTexto] = useState<Record<string, string>>({}); // lo que se está tipeando en las listas
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await getConfigCampos();
        if (cancelled) return;
        const valores: Valores = {};
        for (const c of data.campos) valores[c.ruta] = c.valor;
        setEsquema(data);
        setOriginal(valores);
        setDraft(valores);
        setOpenSections(Object.fromEntries(data.secciones.map((s) => [s.id, s.abierta])));
      } catch (err) {
        if (!cancelled) setLoadError(err instanceof Error ? err.message : "Error desconocido");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!savedBadge) return;
    const t = setTimeout(() => setSavedBadge(false), 3000);
    return () => clearTimeout(t);
  }, [savedBadge]);

  if (loadError) {
    return (
      <div data-testid="config-load-error" role="alert" style={{ color: "var(--error)" }}>
        No pude cargar la configuración: {loadError}
      </div>
    );
  }

  if (!esquema || !draft || !original) {
    return (
      <div data-testid="config-loading" style={{ color: "var(--ink-mute)" }}>
        Cargando configuración…
      </div>
    );
  }

  const visibles = esquema.campos.filter((c) => !c.oculto);
  const rowsToDiff = diffRows(visibles, original, draft);
  const hasChanges = rowsToDiff.length > 0;
  const hasInvalid = visibles.some(
    (c) => (esNumerico(c) && fueraDeRango(c, draft[c.ruta])) || ((c.tipo === "lista" || c.tipo === "lineas") && (draft[c.ruta] as string[]).length === 0),
  );

  const handleField = (c: ConfigCampo, value: Valor) => {
    setDraft((d) => (d ? { ...d, [c.ruta]: value } : d));
    setServerErrors((e) => {
      if (!(c.ruta in e)) return e;
      const { [c.ruta]: _quitado, ...resto } = e;
      return resto;
    });
  };

  const handleReset = () => {
    setListaTexto({});
    setDraft(original);
    setServerErrors({});
  };

  const handleSubmit = async () => {
    const cambios: Record<string, Valor> = {};
    for (const c of visibles) if (!igual(original[c.ruta], draft[c.ruta])) cambios[c.ruta] = draft[c.ruta];
    try {
      await saveConfigCampos(cambios);
    } catch (err) {
      if (err instanceof ConfigCamposError) {
        setServerErrors(err.errores);
        setShowModal(false);
        return;
      }
      throw err; // el modal muestra el error genérico
    }
    setServerErrors({});
    setOriginal(draft);
    setShowModal(false);
    setSavedBadge(true);
  };

  const toggleSection = (id: string) => setOpenSections((prev) => ({ ...prev, [id]: !prev[id] }));

  return (
    <form
      data-testid="config-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (hasChanges && !hasInvalid) setShowModal(true);
      }}
      style={{ display: "flex", flexDirection: "column", gap: 16 }}
    >
      {esquema.secciones.map((section) => {
        const fields = visibles.filter((c) => c.seccion === section.id);
        if (fields.length === 0) return null;
        const isOpen = !!openSections[section.id];
        return (
          <section
            key={section.id}
            className="config-section"
            data-testid={`config-section-${section.id}`}
            data-open={isOpen ? "true" : "false"}
          >
            <button
              type="button"
              className="config-section-header"
              data-testid={`config-section-toggle-${section.id}`}
              aria-expanded={isOpen}
              onClick={() => toggleSection(section.id)}
            >
              <span className="config-section-chevron" aria-hidden="true">
                {isOpen ? "▼" : "▶"}
              </span>
              <span className="config-section-title">{section.titulo}</span>
              <span className="config-section-count">{fields.length}</span>
            </button>
            {isOpen && (
              <div className="config-fields-grid">
                {fields.map((c) => {
                  const val = draft[c.ruta];
                  const id = `config-field-${c.id}`;
                  const outOfRange = esNumerico(c) && fueraDeRango(c, val);
                  const serverError = serverErrors[c.ruta];
                  return (
                    <div
                      key={c.id}
                      data-testid={`config-row-${c.id}`}
                      style={{ display: "flex", flexDirection: "column", gap: 4 }}
                    >
                      <label htmlFor={id} style={{ fontSize: 13, color: "var(--ink)", fontWeight: 500 }}>
                        {c.etiqueta}
                      </label>
                      {c.tipo === "si_no" ? (
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <input
                            id={id}
                            data-testid={`config-input-${c.id}`}
                            type="checkbox"
                            checked={val as boolean}
                            onChange={(e) => handleField(c, e.target.checked)}
                          />
                          <span style={{ fontSize: 13, color: "var(--ink-mute)" }}>
                            {(val as boolean) ? "Activada" : "Desactivada"}
                          </span>
                        </div>
                      ) : c.tipo === "lista" ? (
                        <input
                          id={id}
                          data-testid={`config-input-${c.id}`}
                          className="input"
                          type="text"
                          placeholder="palabras separadas por coma"
                          value={listaTexto[c.ruta] ?? (val as string[]).join(", ")}
                          onChange={(e) => {
                            setListaTexto((t) => ({ ...t, [c.ruta]: e.target.value }));
                            handleField(c, aLista(e.target.value));
                          }}
                          aria-invalid={serverError || (val as string[]).length === 0 ? "true" : "false"}
                        />
                      ) : c.tipo === "texto_largo" || c.tipo === "lineas" ? (
                        <textarea
                          id={id}
                          data-testid={`config-input-${c.id}`}
                          className="input"
                          rows={c.tipo === "lineas" ? 8 : 6}
                          value={listaTexto[c.ruta] ?? (Array.isArray(val) ? val.join("\n") : (val as string))}
                          onChange={(e) => {
                            setListaTexto((t) => ({ ...t, [c.ruta]: e.target.value }));
                            handleField(c, c.tipo === "lineas" ? e.target.value.split("\n").map((x) => x.trim()).filter(Boolean) : e.target.value);
                          }}
                          aria-invalid={serverError ? "true" : "false"}
                        />
                      ) : c.tipo === "texto" ? (
                        <input
                          id={id}
                          data-testid={`config-input-${c.id}`}
                          className="input"
                          type="text"
                          value={val as string}
                          onChange={(e) => handleField(c, e.target.value)}
                        />
                      ) : (
                        <input
                          id={id}
                          data-testid={`config-input-${c.id}`}
                          className="input num"
                          type="number"
                          step={c.paso ?? 1}
                          min={c.minimo ?? 0}
                          max={c.maximo ?? undefined}
                          value={val as number}
                          onChange={(e) => handleField(c, Number(e.target.value))}
                          aria-invalid={outOfRange || serverError ? "true" : "false"}
                        />
                      )}
                      {c.ayuda && (
                        <span data-testid={`config-helper-${c.id}`} style={{ fontSize: 11, color: "var(--ink-mute)" }}>
                          {c.ayuda}
                        </span>
                      )}
                      {outOfRange && (
                        <span data-testid={`config-error-${c.id}`} role="alert" style={{ fontSize: 11, color: "var(--error)" }}>
                          Valor fuera de rango ({c.minimo ?? 0}–{c.maximo ?? "∞"})
                        </span>
                      )}
                      {serverError && (
                        <span data-testid={`config-server-error-${c.id}`} role="alert" style={{ fontSize: 11, color: "var(--error)" }}>
                          {serverError}
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            {isOpen && section.id === "vigia" && <VigiaCalibracion />}
          </section>
        );
      })}

      <div className="config-actions" style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8 }}>
        <button type="submit" className="btn primary" disabled={!hasChanges || hasInvalid} data-testid="config-save">
          Guardar
        </button>
        <button type="button" className="btn ghost" disabled={!hasChanges} onClick={handleReset} data-testid="config-reset">
          Descartar
        </button>
        {savedBadge && (
          <span data-testid="config-saved-badge" role="status" style={{ fontSize: 12, color: "var(--ok, #4ade80)" }}>
            ✓ Guardado · aplicará a próximos presupuestos (puede tardar unos segundos en producción)
          </span>
        )}
      </div>

      {showModal && (
        <ConfigDiffModal rows={rowsToDiff} onCancel={() => setShowModal(false)} onConfirm={handleSubmit} />
      )}
    </form>
  );
}
