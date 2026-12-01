/** Pestañas de Configuración: defaults editables y reglas de negocio (solo lectura). */
"use client";

import { useState } from "react";
import { ConfigForm } from "./ConfigForm";
import { BusinessRulesView } from "./BusinessRulesView";

type Tab = "defaults" | "reglas";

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
