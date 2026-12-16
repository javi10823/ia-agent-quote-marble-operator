import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
const api = vi.hoisted(() => ({ getPedido: vi.fn() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), ...api }));

import { PedidoApiError } from "@/lib/api/types";

beforeEach(() => api.getPedido.mockReset());

async function montar() {
  const { usePedido } = await import("@/lib/hooks/usePedido");
  const ref: { cur: ReturnType<typeof usePedido> | null } = { cur: null };
  function H() {
    ref.cur = usePedido("Q1");
    return null;
  }
  const el = document.createElement("div");
  await act(async () => {
    createRoot(el).render(<H />);
  });
  await act(async () => {
    await Promise.resolve();
  });
  return ref;
}

describe("usePedido: «vieja» la dice el backend, una carga fallida no", () => {
  it("GET /pedido 502 → error con mensaje, no «vieja»", async () => {
    api.getPedido.mockImplementationOnce(() => Promise.reject(new PedidoApiError("error", "HTTP 502", 502)));
    const r = await montar();
    expect(r.cur!.status).toBe("error");
    expect(r.cur!.errorCarga).toMatch(/No se pudo cargar/);
  });
  it("corte de red → error", async () => {
    api.getPedido.mockImplementationOnce(() => Promise.reject(new PedidoApiError("sin_conexion", "No hay conexión.", 0)));
    expect((await montar()).cur!.status).toBe("error");
  });
  it("vista «vieja» del backend → vieja", async () => {
    api.getPedido.mockResolvedValue({ vista: "vieja" });
    expect((await montar()).cur!.status).toBe("vieja");
  });
  it("404 (el backend no ofrece la pantalla) → vieja", async () => {
    api.getPedido.mockImplementationOnce(() => Promise.reject(new PedidoApiError("error", "HTTP 404", 404)));
    expect((await montar()).cur!.status).toBe("vieja");
  });
  it("Reintentar vuelve a pedir y sale del error", async () => {
    api.getPedido.mockRejectedValueOnce(new PedidoApiError("error", "HTTP 502", 502));
    api.getPedido.mockResolvedValue({ vista: "vieja" });
    const r = await montar();
    expect(r.cur!.status).toBe("error");
    await act(async () => {
      r.cur!.recargar();
    });
    await act(async () => {
      await Promise.resolve();
    });
    expect(api.getPedido).toHaveBeenCalledTimes(2);
    expect(r.cur!.status).toBe("vieja");
  });
});
