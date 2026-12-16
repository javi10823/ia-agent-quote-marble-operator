import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { avisoMedida, metrosAMm, PiezasAmbiente } from "@/components/contexto/ambientes/PiezasAmbiente";
import { addPedidoMedida } from "@/lib/api/real";
import type { AmbienteVM } from "@/lib/api/adapters/pedido-from-api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
(globalThis as { React?: unknown }).React = React;

let origFetch: typeof fetch;
beforeEach(() => {
  origFetch = globalThis.fetch;
});
afterEach(() => {
  globalThis.fetch = origFetch;
});

describe("metrosAMm", () => {
  it("medidas normales en metros", () => {
    expect(metrosAMm("1,40")).toBe(1400);
    expect(metrosAMm("2.6")).toBe(2600);
    expect(metrosAMm("0,6")).toBe(600);
    expect(metrosAMm("10")).toBe(10000);
  });
  it("lo que parece cm o mm no pasa como metros", () => {
    expect(metrosAMm("80")).toBeNull();
    expect(metrosAMm("800")).toBeNull();
    expect(metrosAMm("15")).toBeNull();
    expect(metrosAMm("2400")).toBeNull();
  });
  it("vacío, cero, negativo y texto → null", () => {
    for (const t of ["", "0", "-1", "abc"]) expect(metrosAMm(t)).toBeNull();
  });
});

describe("avisoMedida", () => {
  it("sugiere la medida en metros", () => {
    expect(avisoMedida("80")).toBe("Esa medida parece estar en cm o mm: ¿querés decir 0,80 m?");
    expect(avisoMedida("800")).toBe("Esa medida parece estar en cm o mm: ¿querés decir 0,80 m?");
    expect(avisoMedida("240")).toMatch(/2,40 m/);
  });
  it("sin aviso si está bien o no es número", () => {
    expect(avisoMedida("1,4")).toBeNull();
    expect(avisoMedida("")).toBeNull();
    expect(avisoMedida("abc")).toBeNull();
  });
  it("algo imposible de leer como cm o mm dice que es demasiado grande", () => {
    expect(avisoMedida("80000")).toMatch(/demasiado grande/);
  });
});

describe("422 de validación del backend", () => {
  const medida = { descripcion: "Mesada", largo_mm: 80000, ancho_mm: 600 };
  it("detail en lista de pydantic → mensaje legible, no «HTTP 422»", async () => {
    globalThis.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ detail: [{ loc: ["body", "largo_mm"], msg: "less than or equal to 20000" }] }), { status: 422 })) as never;
    const e = await addPedidoMedida("Q1", "cocina", medida).catch((x) => x);
    expect(String(e.message)).not.toMatch(/^HTTP 422$/);
    expect(e.message).toMatch(/medida/);
    expect(e.status).toBe(422);
  });
  it("otro campo: nombra el dato", async () => {
    globalThis.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ detail: [{ loc: ["body", "material"], msg: "x" }] }), { status: 422 })) as never;
    const e = await addPedidoMedida("Q1", "cocina", medida).catch((x) => x);
    expect(e.message).toBe("Revisá estos datos: el material.");
  });
  it("lista sin loc → frase genérica", async () => {
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ detail: [{ msg: "x" }] }), { status: 422 })) as never;
    const e = await addPedidoMedida("Q1", "cocina", medida).catch((x) => x);
    expect(e.message).toMatch(/no son válidos/);
  });
  it("detail como texto sigue igual", async () => {
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ detail: "Pedido cerrado" }), { status: 409 })) as never;
    const e = await addPedidoMedida("Q1", "cocina", medida).catch((x) => x);
    expect(e.message).toBe("Pedido cerrado");
  });
});

describe("formulario de medida", () => {
  it("«80» muestra el aviso y no deja guardar", async () => {
    const amb = { clave: "cocina", piezas: [{ descripcion: "Mesada", medida: null, faltaMedida: true }] } as unknown as AmbienteVM;
    const cargar = vi.fn(async () => ({ ok: true as const }));
    const el = document.createElement("div");
    document.body.appendChild(el);
    await act(async () => {
      createRoot(el).render(<PiezasAmbiente ambiente={amb} cargarMedida={cargar as never} />);
    });
    await act(async () => {
      el.querySelector<HTMLButtonElement>("[data-testid='cargar-medida']")!.click();
    });
    const setVal = (label: string, v: string) => {
      const input = el.querySelector<HTMLInputElement>(`input[aria-label^='${label}']`)!;
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      set.call(input, v);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };
    await act(async () => setVal("Largo", "80"));
    await act(async () => setVal("Ancho", "0,6"));
    expect(el.querySelector("[data-testid='aviso-medida']")!.textContent).toContain("0,80 m");
    expect(el.querySelector<HTMLButtonElement>("button[type='submit']")!.disabled).toBe(true);
    await act(async () => setVal("Largo", "0,8"));
    expect(el.querySelector("[data-testid='aviso-medida']")).toBeNull();
    expect(el.querySelector<HTMLButtonElement>("button[type='submit']")!.disabled).toBe(false);
  });
});
