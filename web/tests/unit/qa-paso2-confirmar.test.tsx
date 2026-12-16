import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { enviarContextoConfirmado } from "@/lib/api/real";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));
const api = vi.hoisted(() => ({ getPedido: vi.fn(), confirmarPedido: vi.fn(), enviarContextoConfirmado: vi.fn() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), ...api }));

let origFetch: typeof fetch;
beforeEach(() => {
  origFetch = globalThis.fetch;
  push.mockReset();
});
afterEach(() => {
  globalThis.fetch = origFetch;
});

const sse = (chunks: object[]) =>
  new Response(chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join(""), { status: 200 });

describe("enviarContextoConfirmado: un fallo del chat no es «confirmado»", () => {
  it("HTTP 500 rechaza", async () => {
    globalThis.fetch = vi.fn(async () => new Response("boom", { status: 500 })) as never;
    await expect(enviarContextoConfirmado("Q1")).rejects.toThrow();
  });
  it("HTTP 429 rechaza", async () => {
    globalThis.fetch = vi.fn(async () => new Response("x", { status: 429 })) as never;
    await expect(enviarContextoConfirmado("Q1")).rejects.toThrow(/tope/);
  });
  it("chunk error + done.error rechaza", async () => {
    globalThis.fetch = vi.fn(async () => sse([{ type: "error", content: "x" }, { type: "done", error: true }])) as never;
    await expect(enviarContextoConfirmado("Q1")).rejects.toThrow();
  });
  it("done.error solo (sin chunk error) rechaza", async () => {
    globalThis.fetch = vi.fn(async () => sse([{ type: "done", error: true }])) as never;
    await expect(enviarContextoConfirmado("Q1")).rejects.toThrow();
  });
  it("respuesta normal sigue siendo ok (null)", async () => {
    globalThis.fetch = vi.fn(async () => sse([{ type: "text", content: "Listo" }, { type: "done" }])) as never;
    await expect(enviarContextoConfirmado("Q1")).resolves.toBeNull();
  });
});

describe("usePedido.confirmar con el chat caído", () => {
  it("no pasa al despiece y deja «Reintentar»", async () => {
    const { usePedido } = await import("@/lib/hooks/usePedido");
    api.getPedido.mockResolvedValue({ vista: "vieja" });
    api.confirmarPedido.mockResolvedValue({ primero: "Q1", presupuestos: [{ id: "Q1" }] });
    api.enviarContextoConfirmado.mockRejectedValue(new Error("Valentina no pudo responder ahora."));
    let last: ReturnType<typeof usePedido> | null = null;
    function H() {
      last = usePedido("Q1");
      return null;
    }
    const el = document.createElement("div");
    await act(async () => {
      createRoot(el).render(<H />);
    });
    await act(async () => {
      await last!.confirmar();
    });
    expect(push).not.toHaveBeenCalled();
    expect(last!.confirmacion.fase).toBe("error");
    expect(last!.confirmacion.hechos).toBe(0);
    expect(last!.confirmacion.mensaje).toMatch(/presupuesto 1 de 1/);
  });
});
