import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
(globalThis as { React?: typeof React }).React = React;

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
const api = vi.hoisted(() => ({ listPiecesForQuote: vi.fn(), addPieceForQuote: vi.fn() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("@/lib/hooks/useChatScoped", () => ({
  useChatScoped: () => ({ panelState: "closed", messages: [], open: vi.fn(), close: vi.fn(), send: vi.fn() }),
}));

const PIEZA = { id: "manual_1", type: "encimera", label: "Pieza nueva", width_mm: 1000, depth_mm: 600,
  quantity: 1, options: {}, origin: "AGREGADO_MANUAL" };
const SIN_LEER = { pieces: [], status: "pending", timeline: [], warnings: [], alertas: [], summary: null };
const RESUMEN = {
  detected: { sectores: 1, mesadas: 1, m2: 0.6, zocalo_ml: 0, alzada_ml: 0, faldones: 0, faldon_ml: 0 },
  gaps: [], questions: [],
  status: { level: "revisar", bloqueantes: 0, a_revisar: 0, preguntas: 0, next_action: "" },
  contexto_incompleto: [{ campo: "material", code: "material", etiqueta: "material", mensaje: "" }],
};
const CARGADO = { ...SIN_LEER, status: "done", pieces: [PIEZA], summary: RESUMEN };

beforeEach(() => {
  api.listPiecesForQuote.mockReset().mockResolvedValueOnce(SIN_LEER);
  api.addPieceForQuote.mockReset().mockResolvedValue(PIEZA);
});

const q = (el: Element, id: string) => el.querySelector<HTMLButtonElement>(`[data-testid="${id}"]`);
const click = (b: HTMLButtonElement | null) => act(async () => void b!.click());

async function cargarUnaPieza() {
  const { DespieceView } = await import("@/components/despiece/DespieceView");
  const el = document.createElement("div");
  document.body.appendChild(el);
  await act(async () => createRoot(el).render(<DespieceView quoteId="Q1" />));
  await click(q(el, "despiece-add-row"));
  return el;
}

describe("después de cargar la primera pieza a mano", () => {
  it("aparece el aviso de datos del Paso 2 y no se puede confirmar", async () => {
    api.listPiecesForQuote.mockResolvedValue(CARGADO);
    const el = await cargarUnaPieza();
    expect(q(el, "despiece-contexto-incompleto")).not.toBeNull();
    expect(q(el, "confirm-despiece")!.disabled).toBe(true);
  });

  it("mientras no se revisó, no se puede confirmar", async () => {
    api.listPiecesForQuote.mockReturnValue(new Promise(() => {}));
    const el = await cargarUnaPieza();
    expect(q(el, "confirm-despiece")!.disabled).toBe(true);
    expect(el.textContent).toContain("Revisando si faltan datos");
  });

  it("si la revisión falla se explica y se puede reintentar", async () => {
    api.listPiecesForQuote.mockRejectedValueOnce(new Error("502")).mockResolvedValue(
      { ...CARGADO, summary: { ...RESUMEN, contexto_incompleto: [] } });
    const el = await cargarUnaPieza();
    expect(q(el, "confirm-despiece")!.disabled).toBe(true);
    expect(q(el, "resumen-fallido")).not.toBeNull();
    await click(q(el, "resumen-reintentar"));
    expect(q(el, "resumen-fallido")).toBeNull();
    expect(q(el, "confirm-despiece")!.disabled).toBe(false);
  });
});
