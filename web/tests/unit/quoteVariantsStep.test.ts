import { describe, expect, test } from "vitest";
import { variantStep } from "@/components/quote/QuoteVariants";

const v = (total_ars: number) => ({
  id: "x",
  material: "Silestone",
  total_ars,
  total_usd: 0,
  status: "draft",
});

describe("variantStep · a qué paso entra al cambiar de variante", () => {
  test("una variante ya calculada abre el cálculo", () => {
    expect(variantStep(v(1_500_000))).toBe("calculo");
  });
  test("una variante sin calcular abre su contexto, no un cálculo vacío", () => {
    expect(variantStep(v(0))).toBe("contexto");
  });
  test("si no se encuentra la variante, también contexto", () => {
    expect(variantStep(undefined)).toBe("contexto");
  });
});
