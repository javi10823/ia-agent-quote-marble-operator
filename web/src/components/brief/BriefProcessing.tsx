/**
 * Estado C procesando del paso 1 · basado en el mockup oficial
 * `00-paso1-C-procesando.html` (estructura/skeleton/timer), sin clonar
 * su sample-data.
 *
 * Cambios Sprint 4 paso-1-processing-statusbar-fix:
 * - Heading, subtexto del heading, status-bar y span secundario son
 *   condicionales según `planName`. Con plano: copy actual ("Estoy
 *   leyendo el plano", etc.). Sin plano: copy genérico ("Estoy
 *   procesando el brief", etc.), sin mencionar plano ni "arquitectos
 *   automáticos" (alinea con architect-match-strict · no asumir
 *   arquitectos cuando no hay evidencia visual).
 * - Timer dinámico en `.status-msg .muted` "(N s · esto suele tardar
 *   12 s, dame uno más)" via `setInterval(1000)` desde mount · mismo
 *   en ambas variantes por consistencia (sin data real de latencia
 *   brief-only vs brief+plano).
 * - `.brief-status` span secundario solo se renderea con plano (sin
 *   plano duplica el copy del heading + status-bar). Antes clonaba
 *   sample-data del mockup ("…arquitecta encontrada (Cueto-Heredia)…")
 *   que mostraba info fabricada para cualquier cliente (Mockup Fidelity
 *   violation #2 del PR #457). Los chips estructurados con progreso
 *   real quedan para el sub-PR `paso-1-sse-stream` (wire de chunks
 *   `action`/`context_analysis` del SSE · Ola 4).
 * - Botón ghost "Completar a mano →" visible cuando elapsed ≥25s
 *   (threshold del mockup) · click muestra alert visual-only (deuda
 *   explícita: sub-PR `paso-1-partial-commit` lo hace funcional).
 * - `preview-card` (filename real + skeleton) se renderea solo cuando hay
 *   `planName`; sin plano se omite (el skeleton no aporta sin archivo).
 *   El sufijo fabricado "· 3 hojas · página 1/3" se eliminó (no hay
 *   page-count real disponible en este sub-PR).
 *
 * Reusa clases legacy `.brief-hero`, `.status-bar.slow`, `.dot`,
 * `.status-msg`, `.processing-stage`, `.preview-card`, `.ph-head`,
 * `.ph-rows`, `.skel[.short|.medium|.long]`, `.cancel-row`, `.spacer`,
 * `.btn.ghost`. Los keyframes de la animación van en un <style> local.
 *
 * Progreso en vivo (11/12/2026): el hook pasa los avisos `action` que manda el
 * agente por SSE. La esfera animada + los pasos + las novedades se arman SOLO con
 * esos avisos (nada simulado): si el agente no avisó nada, se ve la esfera, el
 * reloj y "Leyendo el plano". El paso activo sube cuando aparece un aviso que lo
 * nombra y nunca baja.
 */
"use client";

import { useEffect, useState } from "react";
import { IS_REAL_API } from "@/lib/api";
import type { BriefProgressItem } from "@/lib/types";

interface Props {
  onCancel: () => void;
  planName?: string;
  progress?: BriefProgressItem[];
}

/** Threshold del mockup · timer ≥25s habilita el botón "Completar a mano →". */
const THRESHOLD_PARTIAL_COMMIT_SEC = 25;
/** Pasados estos segundos sin aviso nuevo se muestra el cartel de demora. */
const SLOW_NOTICE_SEC = 30;

const STEPS: { label: string; detail: string; match: RegExp }[] = [
  { label: "Recibí el pedido", detail: "Ya tengo el plano y el brief.", match: /^$/ },
  {
    label: "Leyendo las medidas del plano",
    detail: "Busco las cotas y reconozco cada mesada.",
    match: /medidas|analizando|reconociendo|le[ií] \d+ tramo|modo (plano|texto|edificio)|girado|materiales/i,
  },
  {
    label: "Verificando la lectura",
    detail: "Controlo que las piezas cierren con las medidas.",
    match: /verific/i,
  },
  {
    label: "Armando el despiece",
    detail: "Ordeno las piezas por material para que las revises.",
    match: /presupuesto|calculando|cat[aá]logos|precios/i,
  },
];

/** Sin plano subido (solo texto) los pasos no hablan de "plano". */
export function stepsFor(hasPlan: boolean) {
  if (hasPlan) return STEPS;
  return STEPS.map((st, i) =>
    i === 0
      ? { ...st, detail: "Ya tengo el brief." }
      : i === 1
        ? { ...st, label: "Leyendo las medidas del texto", detail: "Busco las medidas y reconozco cada mesada." }
        : st,
  );
}

/** Antes del primer aviso el agente ya está leyendo: el paso activo mínimo es el 1. */
export function activeStep(progress: BriefProgressItem[]): number {
  let idx = 1;
  for (const p of progress) {
    STEPS.forEach((st, i) => {
      if (i > 0 && st.match.test(p.text)) idx = Math.max(idx, i);
    });
  }
  return idx;
}

const CSS = `
@keyframes bp-spin{to{transform:rotate(360deg)}}
@keyframes bp-spinrev{to{transform:rotate(-360deg)}}
@keyframes bp-pulse{0%,100%{transform:scale(1);opacity:.5}50%{transform:scale(1.16);opacity:.15}}
@keyframes bp-bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
@keyframes bp-blink{0%,100%{opacity:1}50%{opacity:.25}}
@keyframes bp-in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion: reduce){.bp-anim *{animation-duration:.01s !important;animation-iteration-count:1 !important}}
`;

export function BriefProcessing({ onCancel, planName, progress = [] }: Props) {
  // Elapsed dynamic counter · 1Hz desde mount.
  const [elapsedSec, setElapsedSec] = useState(0);
  useEffect(() => {
    const id = setInterval(() => {
      setElapsedSec((s) => s + 1);
    }, 1000);
    return () => clearInterval(id);
  }, []);

  const showPartialCommit = elapsedSec >= THRESHOLD_PARTIAL_COMMIT_SEC;
  const active = activeStep(progress);
  const steps = stepsFor(!!planName);
  const lastAtSec = progress.length ? progress[progress.length - 1].atSec : 0;
  const slow = elapsedSec - lastAtSec >= SLOW_NOTICE_SEC;
  const lastNews = progress.slice(-4).reverse();

  const handlePartialCommit = () => {
    // Visual-only en este sub-PR · deuda explícita `paso-1-partial-commit`.
    if (typeof window !== "undefined") {
      window.alert(
        "Modo parcial: próximamente. Por ahora cancelá y reintentá con menos contenido.",
      );
    }
  };

  return (
    <div className="col brief-stage bp-anim" data-step="brief" data-state="C" style={{ maxWidth: "none", width: "100%", boxSizing: "border-box", margin: 0, paddingLeft: 48, paddingRight: 48 }}>
      <style>{CSS}</style>
      <div className="brief-hero">
        <div className="vbubble-lg" />
        <div className="hero-text">
          <div className="eyebrow">Paso 1 de 5 · Brief · procesando</div>
          <h2>{planName ? "Estoy leyendo el plano" : "Estoy procesando el brief"}</h2>
          <div className="lead">
            {planName
              ? "Extraigo medidas reales (no las marcadas), identifico ambiente, busco el cliente en mi base de arquitectos y armo el contexto del paso 2."
              : "Extraigo datos del cliente, ambiente y armo el contexto del paso 2."}
          </div>
        </div>
      </div>

      <div className="status-bar slow" data-testid="brief-status-bar">
        <div className="dot" />
        <div className="status-msg">
          <em>Valentina</em>{" "}
          {planName ? "está leyendo el plano y extrayendo medidas…" : "está extrayendo datos del brief…"}{" "}
          <span style={{ color: "var(--ink-mute)" }} data-testid="brief-status-timer">
            ({elapsedSec} s · esto suele tardar 12 s, dame uno más)
          </span>
        </div>
      </div>

      <div className="processing-stage" data-testid="brief-processing">
        <div
          style={{
            display: "grid",
            // .processing-stage centra sus hijos (align-items:center): sin width 100% el panel se achica.
            width: "100%",
            gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
            gap: 20,
            alignItems: "stretch",
          }}
        >
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: 14,
              padding: 28,
              border: "1px solid var(--line, #e4dfd5)",
              borderRadius: 16,
              background: "var(--surface, #fff)",
            }}
          >
            <div
              aria-hidden="true"
              style={{ position: "relative", width: 240, height: 240, display: "flex", alignItems: "center", justifyContent: "center" }}
            >
              <div style={{ position: "absolute", inset: 0, borderRadius: "50%", background: "radial-gradient(circle,#0F766E 0%,transparent 70%)", animation: "bp-pulse 2.6s ease-in-out infinite" }} />
              <div style={{ position: "absolute", inset: 12, borderRadius: "50%", border: "2px dashed #9CC9C3", animation: "bp-spin 14s linear infinite" }} />
              <div style={{ position: "absolute", inset: 42, borderRadius: "50%", border: "2px solid #CFE5E1", borderTopColor: "#0F766E", borderRightColor: "#0F766E", animation: "bp-spin 1.6s linear infinite" }} />
              <div style={{ position: "absolute", inset: 70, borderRadius: "50%", border: "2px solid #E6EFED", borderBottomColor: "#0B5F58", animation: "bp-spinrev 2.4s linear infinite" }} />
              <div style={{ position: "absolute", inset: 0, animation: "bp-spin 5s linear infinite" }}>
                <div style={{ position: "absolute", top: 2, left: "50%", marginLeft: -6, width: 12, height: 12, borderRadius: "50%", background: "#D97757" }} />
              </div>
              <div style={{ position: "relative", width: 88, height: 88, borderRadius: "50%", background: "radial-gradient(circle at 32% 28%,#fff 0%,#D9D4C9 38%,#8E9490 100%)", boxShadow: "0 8px 20px rgba(31,36,33,.22)", animation: "bp-bob 3s ease-in-out infinite" }} />
            </div>
            <div style={{ textAlign: "center" }} data-testid="brief-progress-current">
              <div style={{ fontSize: 20, fontWeight: 600 }}>{steps[active].label}</div>
              <div style={{ fontSize: 15, marginTop: 6, color: "var(--ink-mute)" }}>{steps[active].detail}</div>
            </div>
            {planName && (
              <span style={{ fontSize: 13, color: "var(--ink-mute)" }} data-testid="brief-status-snapshot">
                Extrayendo datos del brief y leyendo el plano…
              </span>
            )}
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <ol
              data-testid="brief-progress-steps"
              style={{ listStyle: "none", margin: 0, padding: "16px 20px", border: "1px solid var(--line, #e4dfd5)", borderRadius: 16, background: "var(--surface, #fff)", display: "flex", flexDirection: "column", gap: 10 }}
            >
              {steps.map((st, i) => {
                const done = i < active;
                const isActive = i === active;
                return (
                  <li
                    key={st.label}
                    data-state={done ? "done" : isActive ? "active" : "pending"}
                    style={{ display: "flex", alignItems: "center", gap: 12, minHeight: 28, fontWeight: isActive ? 600 : 500, color: done || isActive ? "inherit" : "var(--ink-mute)" }}
                  >
                    <span
                      aria-hidden="true"
                      style={{ width: 22, height: 22, borderRadius: "50%", flex: "none", display: "flex", alignItems: "center", justifyContent: "center", background: done || isActive ? "#0F766E" : "#fff", border: `2px solid ${done || isActive ? "#0F766E" : "#C9C3B8"}`, color: "#fff", fontSize: 12 }}
                    >
                      {done ? "✓" : isActive ? <span style={{ width: 7, height: 7, borderRadius: "50%", background: "#fff", animation: "bp-blink 1s ease-in-out infinite" }} /> : null}
                    </span>
                    {st.label}
                  </li>
                );
              })}
            </ol>

            <div
              data-testid="brief-progress-news"
              style={{ background: "#1F2421", borderRadius: 16, padding: "14px 18px", display: "flex", flexDirection: "column", gap: 8, minHeight: 90 }}
            >
              <div style={{ fontSize: 12, fontWeight: 600, letterSpacing: ".08em", textTransform: "uppercase", color: "#B9C2BE" }}>
                Novedades del agente
              </div>
              {lastNews.length === 0 && (
                <div style={{ fontSize: 14, color: "#F1EFEA" }}>Arrancando la lectura…</div>
              )}
              {lastNews.map((n) => (
                <div key={`${n.atSec}-${n.text}`} style={{ display: "flex", gap: 10, alignItems: "baseline", animation: "bp-in .4s ease both" }}>
                  <span style={{ fontVariantNumeric: "tabular-nums", fontSize: 12, color: "#9AA5A0", flex: "none", width: 40 }}>
                    {String(Math.floor(n.atSec / 60)).padStart(2, "0")}:{String(n.atSec % 60).padStart(2, "0")}
                  </span>
                  <span style={{ fontSize: 14, lineHeight: 1.4, color: "#F1EFEA" }}>{n.text}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        {slow && (
          <div
            role="status"
            data-testid="brief-slow-notice"
            style={{ marginTop: 16, padding: "12px 16px", borderRadius: 12, background: "#FFF4E5", border: "1px solid #F0C98B", color: "#5B3A06", fontSize: 14 }}
          >
            Esto está tardando más de lo normal. El agente sigue trabajando; si querés, podés cancelar y reintentar.
          </div>
        )}

        <div className="cancel-row">
          <span className="spacer" />
          {/* Maqueta: en producción no hace nada (solo un aviso de "próximamente"). */}
          {!IS_REAL_API && showPartialCommit && (
            <button
              type="button"
              className="btn ghost"
              onClick={handlePartialCommit}
              title="Threshold 25s+ → guarda parcial (chips llenados, brief leído) y avanza a paso 2 con esos datos. Análogo al fallback de despiece #8."
              data-testid="brief-partial-commit"
            >
              Completar a mano →
            </button>
          )}
          <button type="button" className="btn ghost" onClick={onCancel} data-testid="brief-cancel">
            Cancelar
          </button>
        </div>
      </div>
    </div>
  );
}
