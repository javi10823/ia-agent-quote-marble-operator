import { describe, expect, it } from "vitest";
import { activeStep } from "@/components/brief/BriefProcessing";

const aviso = (text: string, atSec = 1) => ({ text, atSec });

describe("activeStep · el paso sale solo de los avisos reales del agente", () => {
  it("sin avisos: ya está leyendo (paso 1)", () => {
    expect(activeStep([])).toBe(1);
  });
  it("sube con cada aviso que nombra un paso", () => {
    expect(activeStep([aviso("📐 Leyendo medidas del plano...")])).toBe(1);
    expect(
      activeStep([
        aviso("📐 Leyendo medidas del plano..."),
        aviso("Verificando lectura del plano..."),
      ]),
    ).toBe(2);
    expect(activeStep([aviso("Calculando precios por material...")])).toBe(3);
  });
  it("nunca baja aunque llegue un aviso viejo después", () => {
    expect(
      activeStep([aviso("Calculando precios por material..."), aviso("📐 Analizando plano...")]),
    ).toBe(3);
  });
  it("los avisos nuevos de lectura no saltean pasos", () => {
    expect(
      activeStep([
        aviso("🔎 Reconociendo mesadas y cotas del plano..."),
        aviso("🧩 Leí 3 tramos en 2 sectores"),
      ]),
    ).toBe(1);
  });
  it("un aviso desconocido no mueve nada", () => {
    expect(activeStep([aviso("⏳ Esperando disponibilidad... (5s)")])).toBe(1);
  });
});

import { stepsFor } from "@/components/brief/BriefProcessing";
describe("pasos del panel sin plano", () => {
  it("con texto solo no menciona el plano", () => {
    const t = stepsFor(false)
      .map((s) => `${s.label} ${s.detail}`)
      .join(" ")
      .toLowerCase();
    expect(t).not.toContain("plano");
    expect(stepsFor(false)[1].label).toBe("Leyendo las medidas del texto");
  });
  it("con plano queda como estaba", () => {
    expect(stepsFor(true)[1].label).toBe("Leyendo las medidas del plano");
  });
});

describe("punto 1 · el último paso del panel", () => {
  it("dice «Armando el despiece», no «presupuestos»", () => {
    for (const hasPlan of [true, false]) {
      expect(stepsFor(hasPlan)[3].label).toBe("Armando el despiece");
    }
  });
});
