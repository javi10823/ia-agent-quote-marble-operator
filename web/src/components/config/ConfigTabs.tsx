/** Pestañas de Configuración: defaults editables y reglas de negocio (solo lectura). */
"use client";

import { useState } from "react";
import { ConfigForm } from "./ConfigForm";
import { BusinessRulesView } from "./BusinessRulesView";
import { DatosIA } from "./DatosIA";

type Tab = "defaults" | "reglas" | "datos_ia";

export function ConfigTabs() {
  const [tab, setTab] = useState<Tab>("defaults");
  const btn = (id: Tab, label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === id}
      onClick={() => setTab(id)}
      data-testid={`config-tab-${id}`}
      className={`btn ${tab === id ? "primary" : "ghost"}`}
      style={{ minHeight: 44 }}
    >
      {label}
    </button>
  );
  return (
    <>
      <div role="tablist" style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 16 }}>
        {btn("defaults", "Defaults operativos")}
        {btn("reglas", "Reglas de negocio")}
        {btn("datos_ia", "Datos de la IA")}
      </div>
      {tab === "defaults" ? (
        <>
          <div className="section-head">
            <h2>Defaults operativos</h2>
            <span className="meta">
              Aplican cuando el brief no especifica · editás y guardás · en cada presupuesto los podés
              sobrescribir a mano desde el paso Contexto.
            </span>
          </div>
          <ConfigForm />
        </>
      ) : tab === "datos_ia" ? (
        <>
          <div className="section-head">
            <h2>Datos de la IA</h2>
            <span className="meta">Cómo viene leyendo la IA y si ya conviene un modelo propio · solo lectura</span>
          </div>
          <DatosIA />
        </>
      ) : (
        <>
          <div className="section-head">
            <h2>Reglas de negocio</h2>
            <span className="meta">Qué aplica el sistema al calcular · solo lectura</span>
          </div>
          <BusinessRulesView />
        </>
      )}
    </>
  );
}
