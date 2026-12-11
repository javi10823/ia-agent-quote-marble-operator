import { describe, expect, it } from "vitest";
import {
  calcEditErrorMessage,
  changedValue,
  editedCount,
  formatLineMoney,
  formatNumberAr,
  parseLocaleNumber,
} from "@/lib/calcEdit";
import { CORRECTION_PROMPT, CORRECTION_REASONS } from "@/lib/despieceReasons";
import type { CalcLine } from "@/lib/api/types";

describe("parseLocaleNumber", () => {
  it.each([
    ["1500", 1500],
    ["1.500", 1500],
    ["1.234,56", 1234.56],
    ["4,83", 4.83],
    ["4.83", 4.83],
    [" 0 ", 0],
  ])("%s → %s", (raw, n) => expect(parseLocaleNumber(raw)).toBe(n));

  it.each(["", "abc", "-5", "1e3", "1,2,3x", "NaN"])("rechaza %j", (raw) =>
    expect(parseLocaleNumber(raw)).toBeNull(),
  );
});

describe("changedValue", () => {
  it("solo devuelve valores válidos y distintos del actual", () => {
    expect(changedValue("1.500", 1000)).toBe(1500);
    expect(changedValue("1000", 1000)).toBeNull();
    expect(changedValue("hola", 1000)).toBeNull();
  });
});

describe("formatLineMoney / editedCount", () => {
  it("formatea por moneda", () => {
    expect(formatLineMoney(1234, "USD")).toBe("USD 1.234");
    expect(formatLineMoney(1234.5, "ARS")).toBe("$1.234,5");
  });
  it("cuenta las líneas editadas", () => {
    const base: Omit<CalcLine, "edited"> = {
      key: "a",
      section: "mo",
      label: "x",
      qty: 1,
      qtyUnit: "",
      unitPrice: 1,
      total: 1,
      currency: "ARS",
      deleted: false,
      editedFields: [],
      original: { qty: 1, unitPrice: 1, total: 1 },
    };
    expect(editedCount(undefined)).toBe(0);
    expect(
      editedCount([
        { ...base, edited: true },
        { ...base, key: "b", edited: false },
      ]),
    ).toBe(1);
  });
});

describe("motivos del paso Cálculo", () => {
  it("tienen pregunta y opciones (espejo del backend, lo verifica test_correction_feedback.py)", () => {
    for (const a of ["calc_edit", "calc_delete"] as const) {
      expect(CORRECTION_PROMPT[a]).toBeTruthy();
      expect(CORRECTION_REASONS[a].length).toBeGreaterThan(2);
    }
  });
});

describe("formatNumberAr (hasta 4 decimales, como guarda el backend)", () => {
  it("muestra 4 decimales y no los recorta a 2", () => {
    expect(formatNumberAr(4.8333)).toBe("4,8333");
    expect(formatNumberAr(2.5)).toBe("2,5");
    expect(formatNumberAr(4.83333333)).toBe("4,8333");
  });
  it("round-trip con parseLocaleNumber: lo que se ve es lo que se guarda", () => {
    for (const n of [4.8333, 1234.5, 0.0001, 1234567.1234, 10]) {
      expect(parseLocaleNumber(formatNumberAr(n))).toBe(n);
    }
  });
  it("changedValue no ve cambio si se re-tipea lo mostrado", () => {
    expect(changedValue(formatNumberAr(4.8333), 4.8333)).toBeNull();
  });
  it("el dinero sigue en 2 decimales (ARS) y 0 (USD)", () => {
    expect(formatLineMoney(10.12345, "ARS")).toBe("$10,12");
    expect(formatLineMoney(10.6, "USD")).toBe("USD 11");
  });
});

describe("calcEditErrorMessage", () => {
  it("presupuesto_enviado explica que está enviado", () => {
    expect(calcEditErrorMessage({ code: "presupuesto_enviado", status: 409 }, "x")).toMatch(
      /ya fue enviado/,
    );
  });
  it("otro 409 (calculo_no_editable) NO dice que está enviado", () => {
    expect(calcEditErrorMessage({ code: "calculo_no_editable", status: 409 }, "x")).toBe("x");
  });
  it("otro error usa el mensaje por defecto", () => {
    expect(calcEditErrorMessage({ status: 500 }, "x")).toBe("x");
    expect(calcEditErrorMessage(new Error("a"), "x")).toBe("x");
  });
});
