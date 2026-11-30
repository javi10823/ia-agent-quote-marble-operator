import { afterEach, describe, expect, it, vi } from "vitest";
import { syncSessionCookie } from "../../src/lib/session-sync";

function stubSession(value: string | null) {
  // getSession() se desactiva sin `window` (SSR): en el entorno de test hay que simularlo.
  vi.stubGlobal("window", {});
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => (k === "op_session_v1" ? value : null),
    setItem: () => {},
    removeItem: () => {},
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("syncSessionCookie", () => {
  it("sin sesión en el navegador no llama al servidor", async () => {
    stubSession(null);
    const f = vi.fn();
    vi.stubGlobal("fetch", f);
    expect(await syncSessionCookie()).toBe(false);
    expect(f).not.toHaveBeenCalled();
  });

  it("con sesión manda el token a /api/session y devuelve true si anduvo", async () => {
    stubSession(JSON.stringify({ username: "javi", token: "jwt-123", loginAt: 1 }));
    const f = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", f);
    expect(await syncSessionCookie()).toBe(true);
    expect(f).toHaveBeenCalledWith(
      "/api/session",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ token: "jwt-123" }) }),
    );
  });

  it("si el servidor falla o no hay red, devuelve false sin romper", async () => {
    stubSession(JSON.stringify({ username: "javi", token: "jwt-123", loginAt: 1 }));
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false }));
    expect(await syncSessionCookie()).toBe(false);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("red")));
    expect(await syncSessionCookie()).toBe(false);
  });
});
