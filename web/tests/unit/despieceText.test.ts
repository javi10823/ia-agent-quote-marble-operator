import { describe, expect, it } from "vitest";
import { despieceToText } from "@/lib/despieceText";
import type { Piece } from "@/lib/api/types";

const pieza = (o: Partial<Piece>): Piece => ({
  id: "t1",
  type: "encimera",
  label: "Mesada 1",
  width_mm: 2810,
  depth_mm: 620,
  quantity: 1,
  options: {},
  origin: "IA",
  ...o,
});

describe("despieceToText", () => {
  it("una fila por pieza, en cm y con coma decimal, más el total", () => {
    const txt = despieceToText([
      pieza({}),
      pieza({ id: "t2", label: "Mesada 2", width_mm: 1520, quantity: 2 }),
    ]);
    const l = txt.split("\n");
    expect(l[0]).toBe("#\tPieza\tLargo (cm)\tAncho (cm)\tCant.\tm² unit.\tm² total\tA verificar");
    expect(l[1]).toBe("1\tMesada 1\t281\t62\t1\t1,74\t1,74\t");
    expect(l[2]).toBe("2\tMesada 2\t152\t62\t2\t0,94\t1,88\t");
    expect(l[3]).toBe("2 piezas · 3,62 m²");
  });

  it("marca las piezas a verificar y copia los avisos", () => {
    const txt = despieceToText(
      [pieza({ needs_review: true, review_reason: "sin cota" })],
      ["Plano sin texto"],
    );
    expect(txt).toContain("\tsin cota");
    expect(txt.endsWith("⚠ Plano sin texto")).toBe(true);
  });

  it("un tab o salto de línea en el nombre no rompe las columnas", () => {
    const l = despieceToText([pieza({ label: "Mesada\t1\nanafe" })])
      .split("\n")[1]
      .split("\t");
    expect(l).toHaveLength(8);
    expect(l[1]).toBe("Mesada 1 anafe");
  });

  it("sin piezas: solo encabezado y total", () => {
    expect(despieceToText([]).split("\n")).toHaveLength(2);
  });
});
