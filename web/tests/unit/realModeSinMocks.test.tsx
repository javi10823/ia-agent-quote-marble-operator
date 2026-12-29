/** Con backend real configurado, nada puede salir de los datos de ejemplo. */
import { act, createElement, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const ID_DE_EJEMPLO = "PRES-2026-018";

async function load(real: boolean) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_API_URL", real ? "http://backend.local" : "");
  return { api: await import("@/lib/api"), mocks: await import("@/lib/api/mocks") };
}

async function render(el: ReactElement) {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const node = document.createElement("div");
  const root = createRoot(node);
  await act(async () => root.render(el));
  return node;
}

describe("modo real sin datos simulados", () => {
  beforeEach(() => vi.resetModules());
  afterEach(() => vi.unstubAllEnvs());

  test("ninguna función exportada es la simulada (salvo los reinicios de test)", async () => {
    const { api, mocks } = await load(true);
    const simuladas = Object.entries(api)
      .filter(([name, value]) => typeof value === "function" && !name.startsWith("_reset"))
      .filter(([name, value]) => value === (mocks as Record<string, unknown>)[name])
      .map(([name]) => name);

    expect(simuladas).toEqual([]);
  });

  test.each(["triggerCalculation", "applyAutoFix", "regenerateDespiece", "getDashboardKpis"])(
    "%s falla en vez de devolver datos de ejemplo",
    async (name) => {
      const { api } = await load(true);
      const fn = (api as unknown as Record<string, (...a: unknown[]) => Promise<unknown>>)[name];
      await expect(fn(ID_DE_EJEMPLO, {})).rejects.toMatchObject({ code: "NOT_AVAILABLE" });
    },
  );

  test("updateContextForQuote falla en vez de devolver datos de ejemplo", async () => {
    const { api } = await load(true);
    await expect(api.updateContextForQuote(ID_DE_EJEMPLO, {})).rejects.toMatchObject({
      code: "NOT_AVAILABLE",
    });
  });

  test("las lecturas sin backend vuelven vacías, también para un id de ejemplo", async () => {
    const { api } = await load(true);
    expect(await api.getValentinaBriefSummary(ID_DE_EJEMPLO)).toBe("");
    expect(await api.getPdfTrace(ID_DE_EJEMPLO)).toEqual({
      traceId: "—",
      promptVersion: "—",
      inputsHash: "—",
      snapshot: "—",
    });
    expect(await api.getAuditSnapshot(ID_DE_EJEMPLO)).toMatchObject({ isEmpty: true, events: [] });
    expect(await api.getPdfV2DiffData(ID_DE_EJEMPLO)).toEqual({
      rows: [],
      summary: [],
      diffCount: 0,
      unchangedCount: 0,
    });
  });

  test("sin backend configurado sigue el modo de ejemplo", async () => {
    const { api, mocks } = await load(false);
    expect(api.triggerCalculation).toBe(mocks.triggerCalculation);
    expect(api.getPdfTrace).toBe(mocks.getPdfTrace);
  });

  test.each([
    [true, 0],
    [false, 2],
  ])("banner de error de cálculo (real=%s) muestra %i acciones simuladas", async (real, n) => {
    await load(real);
    const { PatchErrorBanner } = await import("@/components/calculo/PatchErrorBanner");
    const node = await render(
      createElement(PatchErrorBanner, {
        traceId: "t",
        msg: "m",
        onFix: () => {},
        onRecalcFromScratch: () => {},
      }),
    );
    const acciones = node.querySelectorAll(
      '[data-testid="patch-fix"], [data-testid="patch-recalc-link"]',
    );
    expect(acciones).toHaveLength(n);
  });
});
