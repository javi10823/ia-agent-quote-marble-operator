import { beforeEach, describe, expect, it } from "vitest";
import {
  PENDING_ACK,
  clearPending,
  confirmTurn2,
  loadPending,
  pendingGreeting,
  savePending,
} from "@/lib/pendingInput";

describe("pendingInput", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });
  it("guarda, recupera y borra por presupuesto", () => {
    savePending("q1", { question: "¿Pileta?", answers: [], createdAt: "x" });
    expect(loadPending("q1")?.question).toBe("¿Pileta?");
    expect(loadPending("q2")).toBeNull();
    clearPending("q1");
    expect(loadPending("q1")).toBeNull();
  });
  it("ignora datos rotos", () => {
    window.localStorage.setItem("pending-input:q1", "{no es json");
    expect(loadPending("q1")).toBeNull();
  });
  it("el saludo trae la pregunta y dice cerrar el chat y apretar el botón", () => {
    const g = pendingGreeting("¿La pileta va Johnson?");
    expect(g).toContain("¿La pileta va Johnson?");
    expect(g).toContain("cerrá este chat");
    expect(PENDING_ACK).toContain("Confirmar y seguir");
  });
  it("el segundo turno lleva las respuestas del operador", () => {
    expect(confirmTurn2([])).toBe("Confirmo las piezas y medidas. Seguí con el Paso 2.");
    const t = confirmTurn2(["Respuesta: pileta Johnson", "Respuesta:  zócalo 5 cm "]);
    expect(t).toContain("pileta Johnson | zócalo 5 cm");
    expect(t).not.toContain("Respuesta:");
  });
});
