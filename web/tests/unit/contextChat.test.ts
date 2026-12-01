import { describe, expect, test } from "vitest";
import { fieldChatDraft } from "@/lib/contextChat";

describe("fieldChatDraft", () => {
  test("nombra el campo y el valor actual", () => {
    expect(fieldChatDraft("Frentín / Regrueso", "No lleva")).toBe(
      "Quiero corregir «Frentín / Regrueso» (hoy figura: No lleva). Debería ser: ",
    );
  });
  test("si el campo no tiene dato lo dice", () => {
    expect(fieldChatDraft("Contacto", "—")).toContain("hoy figura: sin dato");
    expect(fieldChatDraft("Contacto", "")).toContain("hoy figura: sin dato");
  });
});
