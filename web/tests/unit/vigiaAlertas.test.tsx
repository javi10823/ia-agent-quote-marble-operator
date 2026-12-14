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
