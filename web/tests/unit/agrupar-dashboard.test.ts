import { describe, expect, it } from "vitest";
import { agruparPorClienteYFecha } from "@/components/dashboard/format";

const q = (id: string, client: string, lastActivityDays?: number) => ({ id, client, lastActivityDays });

describe("agruparPorClienteYFecha", () => {
  it("junta los presupuestos del mismo cliente y día en un bloque, en el orden de aparición", () => {
    const g = agruparPorClienteYFecha([q("1", "Cueto", 0), q("2", "Ana", 0), q("3", "Cueto", 0), q("4", "Cueto", 3)]);
    expect(g.map((x) => x.items.map((i) => i.id))).toEqual([["1", "3"], ["2"], ["4"]]);
  });

  it("el mismo cliente en otro día es otro grupo", () => {
    expect(agruparPorClienteYFecha([q("1", "Cueto", 0), q("2", "Cueto", 1)])).toHaveLength(2);
  });

  it("sin presupuestos no hay grupos", () => {
    expect(agruparPorClienteYFecha([])).toEqual([]);
  });
});
