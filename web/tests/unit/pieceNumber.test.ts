import { describe, expect, it } from "vitest";
import { displayPieceNumber } from "@/lib/pieceNumber";

describe("displayPieceNumber", () => {
  it("piezas del pedido: 2, 2.z1, 2.f1", () => {
    expect(displayPieceNumber("t2")).toBe("2");
    expect(displayPieceNumber("t2-z1")).toBe("2.z1");
    expect(displayPieceNumber("t2-f1")).toBe("2.f1");
  });

  it("piezas agregadas a mano llevan «+» y no muestran el id largo", () => {
    expect(displayPieceNumber("manual_2")).toBe("+2");
    expect(displayPieceNumber("manual_2-z1")).toBe("+2.z1");
    expect(displayPieceNumber("manual_3-f2")).toBe("+3.f2");
  });

  it("otros ids se dejan igual", () => {
    expect(displayPieceNumber("R1")).toBe("R1");
    expect(displayPieceNumber("PRES-2026-018")).toBe("PRES-2026-018");
  });
});
