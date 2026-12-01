import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { deleteQuotes } from "@/lib/api/real";

describe("deleteQuotes", () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  const original = globalThis.fetch;

  beforeEach(() => {
    fetchMock = vi.fn();
    globalThis.fetch = fetchMock as unknown as typeof globalThis.fetch;
  });
  afterEach(() => {
    globalThis.fetch = original;
  });

  test("borra cada presupuesto con keep_drive=true (Drive no se toca)", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    const r = await deleteQuotes(["a", "b"]);
    expect(r).toEqual({ deleted: 2, failed: [] });
    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(urls).toHaveLength(2);
    for (const u of urls) expect(u).toContain("keep_drive=true");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: "DELETE" });
  });

  test("un 404 (el hermano ya se borró con la obra) cuenta como hecho; un error real se informa", async () => {
    fetchMock
      .mockResolvedValueOnce(new Response("{}", { status: 200 }))
      .mockResolvedValueOnce(new Response("{}", { status: 404 }))
      .mockResolvedValueOnce(new Response("{}", { status: 500 }));
    const r = await deleteQuotes(["a", "b", "c"]);
    expect(r).toEqual({ deleted: 2, failed: ["c"] });
  });
});
