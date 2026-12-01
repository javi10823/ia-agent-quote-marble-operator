import { describe, expect, test } from "vitest";
import { isWebRequest } from "@/lib/webRequests";

const base = { id: "web-1", source: "web" as const, isRead: false, status: "pending" as const };

describe("isWebRequest", () => {
  test("pedido nuevo del chatbot sin abrir", () => {
    expect(isWebRequest(base)).toBe(true);
    expect(isWebRequest({ ...base, status: "draft" })).toBe(true);
  });
  test("sin source, se deduce por el prefijo web-", () => {
    expect(isWebRequest({ ...base, source: undefined })).toBe(true);
    expect(isWebRequest({ ...base, source: undefined, id: "abc" })).toBe(false);
  });
  test("ya abierto, generado o enviado es presupuesto", () => {
    expect(isWebRequest({ ...base, isRead: true })).toBe(false);
    expect(isWebRequest({ ...base, status: "validated" })).toBe(false);
    expect(isWebRequest({ ...base, status: "sent" })).toBe(false);
  });
  test("los del operador nunca son pedidos", () => {
    expect(isWebRequest({ ...base, id: "x", source: "operator" })).toBe(false);
  });
});
