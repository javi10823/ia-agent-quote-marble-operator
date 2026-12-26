import React from "react";
import { describe, expect, it, vi } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
(globalThis as { React?: typeof React }).React = React;

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
const AVISO = "No se pudo leer el plano (la respuesta llegó cortada). Cargá las piezas a mano o volvé a subirlo.";
const estado = vi.hoisted(() => ({ status: "pending" }));
vi.mock("@/lib/hooks/useDespiece", () => ({
  useDespiece: () => ({
    pieces: [], timeline: [], alertas: [], summary: null, state: "idle", error: null,
    status: estado.status, warnings: [AVISO], isDirty: false, editedCount: 0,
    rejected: false, chatFlagged: null,
  }),
}));
vi.mock("@/lib/hooks/useChatScoped", () => ({
  useChatScoped: () => ({ panelState: "closed", messages: [], open: vi.fn(), close: vi.fn(), send: vi.fn() }),
}));

async function montar() {
  const { DespieceView } = await import("@/components/despiece/DespieceView");
  const el = document.createElement("div");
  await act(async () => {
    createRoot(el).render(<DespieceView quoteId="Q1" />);
  });
  return el;
}

describe("un plano que no se pudo leer se ve en el despiece", () => {
  it.each(["pending", "failed"])("estado %s", async (status) => {
    estado.status = status;
    const el = await montar();
    expect(el.querySelector('[data-testid="despiece-warning"]')?.textContent).toBe(AVISO);
  });
});
