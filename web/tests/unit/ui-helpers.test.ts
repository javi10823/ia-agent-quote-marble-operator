import { describe, expect, it } from "vitest";
import { usableBriefSummary } from "../../src/lib/contextBanner";
import { displayPieceNumber } from "../../src/lib/pieceNumber";

describe("usableBriefSummary", () => {
  it("la frase genérica del backend cuenta como sin resumen", () => {
    expect(
      usableBriefSummary("extraje los datos del brief — revisalos y editá lo que haga falta"),
    ).toBeNull();
    expect(usableBriefSummary("  Extraje los datos…")).toBeNull();
  });
  it("un resumen propio se conserva", () => {
    expect(usableBriefSummary("Pereyra · Silestone Blanco Norte · 6,5 m²")).toBe(
      "Pereyra · Silestone Blanco Norte · 6,5 m²",
    );
  });
  it("vacío o nulo es sin resumen", () => {
    expect(usableBriefSummary(null)).toBeNull();
    expect(usableBriefSummary(undefined)).toBeNull();
    expect(usableBriefSummary("   ")).toBeNull();
  });
});

describe("displayPieceNumber", () => {
  it("t2 -> 2", () => expect(displayPieceNumber("t2")).toBe("2"));
  it("zócalos y faldones: t2-z1 -> 2.z1, t3-f2 -> 3.f2", () => {
    expect(displayPieceNumber("t2-z1")).toBe("2.z1");
    expect(displayPieceNumber("t3-f2")).toBe("3.f2");
  });
  it("otros ids no se tocan", () => {
    expect(displayPieceNumber("R5")).toBe("R5");
    expect(displayPieceNumber("PRES-2026-018")).toBe("PRES-2026-018");
  });
});
