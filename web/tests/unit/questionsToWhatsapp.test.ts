import { describe, expect, it } from "vitest";
import { questionsToWhatsapp } from "@/lib/despieceText";

const q = (question: string, recommended: string | null) => ({
  question,
  recommended,
  options: [
    { value: "0.60", label: "0.60 m" },
    { value: "0.70", label: "0.70 m" },
  ],
});

describe("questionsToWhatsapp", () => {
  it("sin preguntas devuelve vacío", () => {
    expect(questionsToWhatsapp([])).toBe("");
  });
  it("numera las preguntas, lista las opciones y marca la habitual", () => {
    const t = questionsToWhatsapp([q("¿Profundidad de la isla?", "0.60"), q("¿Pileta?", null)]);
    expect(t).toContain("1. ¿Profundidad de la isla?");
    expect(t).toContain("   - 0.60 m (lo habitual)");
    expect(t).toContain("   - 0.70 m\n");
    expect(t).toContain("2. ¿Pileta?");
    expect(t.split("(lo habitual)").length - 1).toBe(1);
  });
});
