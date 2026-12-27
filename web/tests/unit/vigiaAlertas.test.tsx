import React from "react";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { VigiaAlertas } from "@/components/despiece/VigiaAlertas";
import type { VigiaAlerta } from "@/lib/api/types";

const ALERTAS: VigiaAlerta[] = [
  {
    codigo: "LARGO_PIEZA",
    pieza_id: "t1",
    ambiente: "bano",
    texto: "Revisá: “Vanitory” mide 3,00 m de largo.",
    valor: 3,
    min: null,
    max: 2.2,
  },
  {
    codigo: "AMBIENTE_M2",
    pieza_id: null,
    ambiente: "cocina",
    texto: "Revisá: la cocina dio 9,40 m².",
    valor: 9.4,
    min: 1.5,
    max: 8,
  },
  {
    codigo: "PLACA",
    pieza_id: "t2",
    ambiente: "cocina",
    texto: "Revisá: no entra en una placa.",
    valor: [3, 2],
    min: null,
    max: [2.9, 1.7],
  },
];

describe("VigiaAlertas", () => {
  it("dibuja un aviso por alerta, con su texto y la clase amarilla", () => {
    const h = renderToStaticMarkup(<VigiaAlertas alertas={ALERTAS} onGoToPiece={() => {}} />);
    expect(h.match(/data-testid="vigia-alerta"/g)).toHaveLength(3);
    expect(h.match(/class="despiece-warning"/g)).toHaveLength(3);
    expect(h).toContain("Vanitory");
    expect(h).toContain("la cocina dio 9,40 m²");
  });
  it("sin alertas no dibuja nada", () => {
    expect(renderToStaticMarkup(<VigiaAlertas alertas={[]} />)).toBe("");
  });
  it("el aviso con pieza es un botón de 44 px; el del ambiente entero, un recuadro", () => {
    const h = renderToStaticMarkup(<VigiaAlertas alertas={ALERTAS} onGoToPiece={() => {}} />);
    expect(h.match(/<button/g)).toHaveLength(2);
    expect(h).toContain("min-height:44px");
    expect(h).toContain(
      '<div class="despiece-warning" data-testid="vigia-alerta" data-codigo="AMBIENTE_M2">',
    );
  });
  it("tocar el aviso lleva a su pieza", () => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const onGo = vi.fn();
    const el = document.createElement("div");
    document.body.appendChild(el);
    const root = createRoot(el);
    act(() => root.render(<VigiaAlertas alertas={ALERTAS} onGoToPiece={onGo} />));
    act(() => {
      el.querySelector<HTMLButtonElement>('[data-pieza="t2"]')!.click();
    });
    expect(onGo).toHaveBeenCalledWith("t2");
    act(() => root.unmount());
  });
});

// ── Dos estados: amarillo (info) y rojo (confirmar, con botón) ──────────────────────────────────
const ROJA: VigiaAlerta = {
  codigo: "LARGO_PIEZA", pieza_id: "t1", ambiente: "cocina", texto: "Revisá: “Mesada” mide 24,00 m de largo.",
  valor: 24, min: null, max: 5.5, severidad: "confirmar", clave: "LARGO_PIEZA|t1|24.0", confirmada: false,
};

vi.mock("@/lib/api", () => ({ confirmarAnomalias: vi.fn() }));
import { confirmarAnomalias } from "@/lib/api";
import { ApiError } from "@/lib/api/types";

function montar(ui: React.ReactElement) {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const el = document.createElement("div");
  document.body.appendChild(el);
  const root = createRoot(el);
  act(() => root.render(ui));
  return { el, root };
}
const tick = () => act(async () => { await Promise.resolve(); });

describe("VigiaAlertas · alerta roja (confirmar)", () => {
  it("una alerta info NO tiene botón de confirmar", () => {
    const h = renderToStaticMarkup(<VigiaAlertas alertas={[{ ...ALERTAS[1], severidad: "info" }]} quoteId="q1" />);
    expect(h).not.toContain("vigia-confirmar");
  });
  it("la roja muestra lo detectado, el máximo habitual y el valor DENTRO del botón", () => {
    const h = renderToStaticMarkup(<VigiaAlertas alertas={[ROJA]} quoteId="q1" onGoToPiece={() => {}} />);
    expect(h).toContain("Medida fuera de lo habitual");
    expect(h).toContain("24,00 m");
    expect(h).toContain("5,50 m");
    expect(h).toContain("Confirmar 24,00 m");
    expect(h).toContain("Corregir medida");
    expect(h).toContain("min-height:44px");
  });
  it("sin quoteId no se puede confirmar: se ve como aviso común", () => {
    expect(renderToStaticMarkup(<VigiaAlertas alertas={[ROJA]} />)).not.toContain("vigia-confirmar");
  });
  it("una ya confirmada queda como constancia, sin botón", () => {
    const h = renderToStaticMarkup(<VigiaAlertas alertas={[{ ...ROJA, confirmada: true }]} quoteId="q1" />);
    expect(h).toContain("✓ Confirmada");
    expect(h).not.toContain("vigia-confirmar");
  });
  it("confirmar manda SU clave y después recarga", async () => {
    vi.mocked(confirmarAnomalias).mockResolvedValueOnce(undefined);
    const onRefresh = vi.fn();
    const { el, root } = montar(<VigiaAlertas alertas={[ROJA]} quoteId="q1" onRefresh={onRefresh} />);
    act(() => el.querySelector<HTMLButtonElement>('[data-testid="vigia-confirmar"]')!.click());
    await tick();
    expect(confirmarAnomalias).toHaveBeenCalledWith("q1", ["LARGO_PIEZA|t1|24.0"]);
    expect(onRefresh).toHaveBeenCalledTimes(1);
    act(() => root.unmount());
  });
  it("mientras envía el botón queda deshabilitado (sin doble click)", async () => {
    let soltar!: () => void;
    vi.mocked(confirmarAnomalias).mockClear();
    vi.mocked(confirmarAnomalias).mockReturnValueOnce(new Promise<void>((r) => { soltar = r; }));
    const { el, root } = montar(<VigiaAlertas alertas={[ROJA]} quoteId="q1" />);
    const b = () => el.querySelector<HTMLButtonElement>('[data-testid="vigia-confirmar"]')!;
    act(() => b().click());
    await tick();
    expect(b().disabled).toBe(true);
    act(() => b().click());
    expect(confirmarAnomalias).toHaveBeenCalledTimes(1);
    await act(async () => { soltar(); await Promise.resolve(); });
    act(() => root.unmount());
  });
  it("422 anomalia_no_abierta: avisa que la medida cambió y recarga", async () => {
    vi.mocked(confirmarAnomalias).mockRejectedValueOnce(new ApiError("ANOMALIA_NO_ABIERTA", "x", 422));
    const onRefresh = vi.fn();
    const { el, root } = montar(<VigiaAlertas alertas={[ROJA]} quoteId="q1" onRefresh={onRefresh} />);
    act(() => el.querySelector<HTMLButtonElement>('[data-testid="vigia-confirmar"]')!.click());
    await tick();
    expect(el.querySelector('[data-testid="vigia-confirmar-error"]')!.textContent).toContain("La medida cambió");
    expect(onRefresh).toHaveBeenCalledTimes(1);
    act(() => root.unmount());
  });
  it("409: dice que el presupuesto ya fue enviado y no recarga", async () => {
    vi.mocked(confirmarAnomalias).mockRejectedValueOnce(new ApiError("PRESUPUESTO_ENVIADO", "x", 409));
    const onRefresh = vi.fn();
    const { el, root } = montar(<VigiaAlertas alertas={[ROJA]} quoteId="q1" onRefresh={onRefresh} />);
    act(() => el.querySelector<HTMLButtonElement>('[data-testid="vigia-confirmar"]')!.click());
    await tick();
    expect(el.querySelector('[data-testid="vigia-confirmar-error"]')!.textContent).toContain("ya fue enviado");
    expect(onRefresh).not.toHaveBeenCalled();
    act(() => root.unmount());
  });
  it("Corregir medida lleva a la pieza", () => {
    const onGo = vi.fn();
    const { el, root } = montar(<VigiaAlertas alertas={[ROJA]} quoteId="q1" onGoToPiece={onGo} />);
    act(() => el.querySelector<HTMLButtonElement>('[data-testid="vigia-corregir"]')!.click());
    expect(onGo).toHaveBeenCalledWith("t1");
    act(() => root.unmount());
  });
});

describe("VigiaAlertas · se cobra distinto del despiece confirmado", () => {
  const cobrado: VigiaAlerta = {
    codigo: "COBRADO_DISTINTO",
    pieza_id: null,
    ambiente: null,
    texto: "Revisá: “Zócalo lateral” (0,60 × 0,05 m) no se está cobrando.",
    valor: ["Zócalo lateral", "0,60 × 0,05 m", 1, "nada"],
    min: null,
    max: null,
    severidad: "confirmar",
    clave: "COBRADO_DISTINTO||x",
    confirmada: false,
  };
  it("sin otros avisos se muestra, con su título y el botón para confirmar", () => {
    const h = renderToStaticMarkup(<VigiaAlertas alertas={[cobrado]} quoteId="q1" />);
    expect(h).toContain("Se cobra distinto del despiece confirmado");
    expect(h).toContain("Confirmar y cobrar así");
    expect(h).not.toContain("Medida fuera de lo habitual");
    expect(h).not.toContain("Corregir medida");
  });
});
