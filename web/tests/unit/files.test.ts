import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

async function load(apiUrl: string) {
  vi.stubEnv("NEXT_PUBLIC_API_URL", apiUrl);
  vi.resetModules();
  return await import("@/lib/files");
}

describe("absoluteFileUrl", () => {
  it("resuelve la ruta relativa contra la API, no contra la web", async () => {
    const { absoluteFileUrl } = await load("https://api.example.up.railway.app/");
    expect(absoluteFileUrl("/files/abc/Presupuesto Prueba.pdf")).toBe(
      "https://api.example.up.railway.app/files/abc/Presupuesto%20Prueba.pdf",
    );
  });

  it("deja pasar una dirección que ya es completa", async () => {
    const { absoluteFileUrl } = await load("https://api.example.up.railway.app");
    expect(absoluteFileUrl("https://drive.google.com/x")).toBe("https://drive.google.com/x");
  });
});

describe("checkFile", () => {
  const api = "https://api.example.up.railway.app";

  it("ok cuando el archivo existe o redirige a Drive", async () => {
    const { checkFile } = await load(api);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ type: "opaqueredirect", ok: false, status: 0 }),
    );
    expect(await checkFile("/files/a/b.pdf")).toBe("ok");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ type: "basic", ok: true, status: 200 }));
    expect(await checkFile("/files/a/b.pdf")).toBe("ok");
  });

  it("missing en 404, auth en 401, error en lo demás", async () => {
    const { checkFile } = await load(api);
    const mk = (status: number) => vi.fn().mockResolvedValue({ type: "basic", ok: false, status });
    vi.stubGlobal("fetch", mk(404));
    expect(await checkFile("/files/a/b.pdf")).toBe("missing");
    vi.stubGlobal("fetch", mk(401));
    expect(await checkFile("/files/a/b.pdf")).toBe("auth");
    vi.stubGlobal("fetch", mk(500));
    expect(await checkFile("/files/a/b.pdf")).toBe("error");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("red")));
    expect(await checkFile("/files/a/b.pdf")).toBe("error");
  });

  it("sin API configurada (modo de prueba) no consulta nada", async () => {
    const { checkFile } = await load("");
    const f = vi.fn();
    vi.stubGlobal("fetch", f);
    expect(await checkFile("/files/a/b.pdf")).toBe("ok");
    expect(f).not.toHaveBeenCalled();
  });
});
