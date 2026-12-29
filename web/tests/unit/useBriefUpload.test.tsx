/** Paso 1: sin confirmación no se avanza, y el reintento no crea otro presupuesto. */
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const push = vi.fn();
const create = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/api", async () => ({
  ApiError: (await import("@/lib/api/types")).ApiError,
  createDraftQuote: (...args: unknown[]) => create(...args),
}));

import { ApiError } from "@/lib/api/types";
import { useBriefUpload } from "@/lib/hooks/useBriefUpload";
import type { BriefFormData } from "@/lib/types";

const FORM: BriefFormData = {
  planFile: null,
  photos: [],
  briefText: "cocina en L",
  cliente: "Prueba",
  ambiente: "",
  plazo: "",
};

type Options = { existingQuoteId?: string; onCreated?: (id: string) => void };

/** Simula el cliente: crea (o reusa) el presupuesto y después termina como diga `end`. */
const attempt = (end: () => unknown) => async (_input: unknown, opts: Options) => {
  const id = opts.existingQuoteId ?? "q-1";
  opts.onCreated?.(id);
  end();
  return { id };
};
const cut = attempt(() => {
  throw new ApiError("BRIEF_UNCONFIRMED", "Se cortó la conexión.");
});
const ok = attempt(() => undefined);

describe("useBriefUpload", () => {
  let hook: ReturnType<typeof useBriefUpload>;
  let root: Root;

  beforeEach(async () => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    push.mockReset();
    create.mockReset();
    root = createRoot(document.createElement("div"));
    function Probe() {
      hook = useBriefUpload();
      return null;
    }
    await act(async () => root.render(createElement(Probe)));
  });

  afterEach(() => act(() => root.unmount()));

  test("sin confirmación no navega y ofrece abrir el creado", async () => {
    create.mockImplementationOnce(cut);
    await act(() => hook.submit(FORM));

    expect(push).not.toHaveBeenCalled();
    expect(hook.state).toBe("error");
    expect(hook.pendingQuoteId).toBe("q-1");

    act(() => hook.openPending());
    expect(push).toHaveBeenCalledWith("/quotes/q-1/contexto");
  });

  test("reintentar lo mismo usa el mismo presupuesto", async () => {
    create.mockImplementationOnce(cut).mockImplementationOnce(ok);
    await act(() => hook.submit(FORM));
    await act(() => hook.submit(FORM));

    expect((create.mock.calls[1][1] as Options).existingQuoteId).toBe("q-1");
    expect(push).toHaveBeenCalledWith("/quotes/q-1/contexto");
    expect(hook.pendingQuoteId).toBeNull();
  });

  test("si cambia el pedido, crea uno nuevo", async () => {
    create.mockImplementationOnce(cut).mockImplementationOnce(ok);
    await act(() => hook.submit(FORM));
    await act(() => hook.submit({ ...FORM, cliente: "Otra persona" }));

    expect((create.mock.calls[1][1] as Options).existingQuoteId).toBeUndefined();
  });

  test("cancelar no muestra error y el reintento tampoco duplica", async () => {
    create
      .mockImplementationOnce(
        attempt(() => {
          throw new DOMException("cancelado", "AbortError");
        }),
      )
      .mockImplementationOnce(ok);
    await act(() => hook.submit(FORM));
    expect(hook.state).toBe("idle");
    expect(push).not.toHaveBeenCalled();

    await act(() => hook.submit(FORM));
    expect((create.mock.calls[1][1] as Options).existingQuoteId).toBe("q-1");
  });

  test("si el presupuesto pendiente ya no existe, lo suelta", async () => {
    create.mockImplementationOnce(cut).mockImplementationOnce(
      attempt(() => {
        throw new ApiError("BRIEF_PROCESS_FAILED", "404", 404);
      }),
    );
    await act(() => hook.submit(FORM));
    await act(() => hook.submit(FORM));

    expect(hook.pendingQuoteId).toBeNull();
  });

  test("un pedido distinto no deja el botón apuntando al anterior", async () => {
    create.mockImplementationOnce(cut).mockImplementationOnce(async () => {
      throw new ApiError("CREATE_QUOTE_FAILED", "No se pudo crear.", 500);
    });
    await act(() => hook.submit(FORM));
    await act(() => hook.submit({ ...FORM, cliente: "Otra persona" }));

    expect(hook.pendingQuoteId).toBeNull();
  });
});
