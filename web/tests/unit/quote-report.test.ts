import { describe, expect, test } from "vitest";
import { formatQuoteReport } from "@/lib/utils/quote-report";

describe("formatQuoteReport", () => {
  test("incluye pedido, brief, contexto, despiece y cálculo", () => {
    const t = formatQuoteReport({
      detail: {
        id: "q1",
        client_name: "Laura",
        client_phone: "341",
        material: "Silestone",
        status: "pending",
        messages: [{ role: "user", content: "Mesada 2 x 0,60" }],
        quote_breakdown: { total_ars: 10 },
      },
      context: { cliente: { value: "Laura", origin: "BRIEF" } },
      pieces: [{ id: "P1", largo: 200 }],
      calculation: { totals: { ars: 10 } },
    });
    for (const s of [
      "PEDIDO",
      "BRIEF / CONVERSACIÓN",
      "Mesada 2 x 0,60",
      "cliente: Laura  [BRIEF]",
      "DESPIECE",
      '"largo": 200',
      "CÁLCULO",
      "DESGLOSE CRUDO",
    ]) {
      expect(t).toContain(s);
    }
  });
  test("una sección que falló se avisa y las demás siguen", () => {
    const t = formatQuoteReport({ detail: { id: "q1" }, errors: { calculation: "HTTP 500" } });
    expect(t).toContain("(no se pudo cargar: HTTP 500)");
    expect(t).toContain("ID: q1");
  });
});

describe("brief original completo", () => {
  test("si el presupuesto es uno de varios materiales, se copia el pedido entero", () => {
    const txt = formatQuoteReport({
      detail: {
        id: "x",
        quote_breakdown: { brief_original: "mesada en silestone y en negro brasil" },
        messages: [],
      },
    });
    expect(txt).toContain("BRIEF ORIGINAL (completo)");
    expect(txt).toContain("mesada en silestone y en negro brasil");
  });
  test("sin brief original no agrega la sección", () => {
    expect(formatQuoteReport({ detail: { id: "x", messages: [] } })).not.toContain(
      "BRIEF ORIGINAL",
    );
  });
});
