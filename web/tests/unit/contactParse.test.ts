import { describe, expect, test } from "vitest";
import { parseContact } from "@/lib/contactParse";

describe("parseContact", () => {
  test("teléfono y email", () => {
    expect(parseContact("Tel: 3415550101 · Email: Laura.Test@example.com")).toEqual({
      client_phone: "3415550101",
      client_email: "laura.test@example.com",
    });
  });
  test("solo uno de los dos", () => {
    expect(parseContact("+54 341 5 617 808")).toEqual({ client_phone: "+54 341 5 617 808" });
    expect(parseContact("a@b.com")).toEqual({ client_email: "a@b.com" });
  });
  test("sin datos usables", () => {
    expect(parseContact("no tiene")).toBeNull();
  });
});
