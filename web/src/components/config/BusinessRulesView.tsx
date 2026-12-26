/**
 * Reglas de negocio vigentes, en lenguaje de operador (solo lectura).
 * Los números salen de la configuración en vivo (GET /api/reglas-de-negocio): lo que se lee acá es lo
 * que el sistema aplica al calcular. Cada regla dice si es un valor configurable o una regla fija del código.
 */
"use client";

import { useEffect, useState } from "react";
import { getBusinessRulesOverview, type BusinessRulesSection } from "@/lib/api";

export function BusinessRulesView() {
  const [sections, setSections] = useState<BusinessRulesSection[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    getBusinessRulesOverview()
      .then((s) => alive && setSections(s))
      .catch(() => alive && setError("No pude cargar las reglas. Probá de nuevo."));
    return () => {
      alive = false;
    };
  }, []);

  if (error) return <p role="alert" style={{ color: "var(--error)" }}>{error}</p>;
  if (!sections) return <p className="font-mono" style={{ fontSize: 12, color: "var(--ink-mute)" }}>Cargando reglas…</p>;

  return (
    <div data-testid="business-rules" style={{ display: "grid", gap: 20, maxWidth: 860 }}>
      <p style={{ fontSize: 13, color: "var(--ink-soft)", margin: 0, lineHeight: 1.5 }}>
        Todo lo que el sistema aplica al armar un presupuesto, en un solo lugar. Los números se leen de la
        configuración vigente. <strong>Editable en pantalla</strong>: lo cambiás vos en «Defaults operativos».{" "}
        <strong>Solo en archivo</strong>: es un valor configurable, pero todavía no tiene pantalla (se cambia pidiéndolo).{" "}
        <strong>Fijo en el código</strong>: se cambia con una modificación del sistema.
      </p>
      {sections.map((s) => (
        <section key={s.id} data-testid={`rules-${s.id}`} style={{ border: "1px solid var(--line)", borderRadius: 12, overflow: "hidden" }}>
          <header style={{ padding: "12px 16px", background: "var(--surface)", borderBottom: "1px solid var(--line)" }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 500 }}>{s.title}</h3>
            {s.intro && <div style={{ fontSize: 12, color: "var(--ink-mute)", marginTop: 4 }}>{s.intro}</div>}
          </header>
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {s.rules.map((r, i) => (
              <li
                key={i}
                style={{
                  display: "flex", gap: 12, alignItems: "flex-start", padding: "10px 16px",
                  borderTop: i === 0 ? "none" : "1px solid var(--line)", fontSize: 13.5, lineHeight: 1.5,
                }}
              >
                <span style={{ flex: 1, minWidth: 0 }}>{r.text}</span>
                <span
                  className="font-mono"
                  style={{
                    flex: "none", fontSize: 10, letterSpacing: "0.05em", textTransform: "uppercase", padding: "3px 8px",
                    borderRadius: 99, border: "1px solid var(--line)",
                    color: r.kind === "pantalla" ? "var(--accent, #a9c1d6)" : "var(--ink-mute)",
                  }}
                >
                  {r.kind === "pantalla" ? "Editable en pantalla" : r.kind === "fijo" ? "Fijo en el código" : "Solo en archivo"}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
