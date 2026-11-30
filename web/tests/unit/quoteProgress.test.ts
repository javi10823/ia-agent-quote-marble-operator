import { describe, expect, it } from "vitest";
import { entryPath, entryStep, progressOrder } from "@/lib/quoteProgress";

describe("quoteProgress", () => {
  it("generado (validated) o enviado abre en el cálculo", () => {
    expect(entryStep({ status: "validated", amount: 100 })).toBe("calculo");
    expect(entryStep({ status: "sent" })).toBe("calculo");
  });

  it("con monto calculado y sin PDF abre en el cálculo", () => {
    expect(entryStep({ status: "draft", amount: 153004 })).toBe("calculo");
    expect(entryStep({ status: "pending", amount: 1 })).toBe("calculo");
  });

  it("borrador sin monto abre en el contexto", () => {
    expect(entryStep({ status: "draft", amount: 0 })).toBe("contexto");
    expect(entryStep({ status: "draft" })).toBe("contexto");
    expect(entryStep({})).toBe("contexto");
  });

  it("arma la ruta", () => {
    expect(entryPath({ id: "abc", status: "validated" })).toBe("/quotes/abc/calculo");
    expect(entryPath({ id: "abc", status: "draft" })).toBe("/quotes/abc/contexto");
  });

  it("progreso: validado = 5, el resto no se asume", () => {
    expect(progressOrder("validated")).toBe(5);
    expect(progressOrder("sent")).toBe(5);
    expect(progressOrder("draft")).toBe(0);
    expect(progressOrder(undefined)).toBe(0);
  });
});
