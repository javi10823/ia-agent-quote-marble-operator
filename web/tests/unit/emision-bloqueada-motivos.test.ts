/**
 * Cuando el backend corta la emisión (422) manda la lista de errores comerciales críticos en `detail`.
 * La pantalla tiene que mostrar esos motivos, no «Unprocessable Entity».
 */
import { afterEach, describe, expect, test, vi } from "vitest";
import { triggerPdfGeneration, triggerPdfV2Generation } from "@/lib/api/real";
import { ApiError } from "@/lib/api/types";

function respuesta422(detail: unknown): Response {
  return new Response(JSON.stringify({ detail }), {
    status: 422,
    statusText: "Unprocessable Entity",
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("emisión bloqueada: el motivo llega a la pantalla", () => {
  test("generar: una lista de motivos se muestra completa", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta422(["Regrueso sin metros", "Falta la medida de Baño"])));
    const err = await triggerPdfGeneration("q1").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toContain("Regrueso sin metros");
    expect(err.message).toContain("Falta la medida de Baño");
    expect(err.message).not.toContain("Unprocessable");
  });

  test("regenerar: lo mismo con /regenerate", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta422(["El cálculo está desactualizado"])));
    const err = await triggerPdfV2Generation("q1").catch((e) => e);
    expect(err.message).toContain("El cálculo está desactualizado");
  });

  test("un detail de texto sigue funcionando", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta422("sin_cambios")));
    const err = await triggerPdfGeneration("q1").catch((e) => e);
    expect(err.message).toBe("sin_cambios");
  });

  test("una lista vacía cae al texto de estado, no a un mensaje vacío", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta422([])));
    const err = await triggerPdfGeneration("q1").catch((e) => e);
    expect(err.message).toBe("Unprocessable Entity");
  });
});
