import React from "react";
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { RichText } from "@/components/chat/RichText";

const html = (t: string) => renderToStaticMarkup(<RichText text={t} />);

describe("RichText", () => {
  it("negrita y cursiva sin asteriscos sueltos", () => {
    const h = html("Es **muy** importante y *esto* también");
    expect(h).toContain("<strong>muy</strong>");
    expect(h).toContain("<em>esto</em>");
    expect(h).not.toContain("**");
  });
  it("lista con guiones", () => {
    const h = html("Piezas:\n- Isla\n- Mesada");
    expect(h).toContain("<ul");
    expect(h.match(/<li>/g)).toHaveLength(2);
  });
  it("lista numerada con negrita adentro", () => {
    const h = html("1. **Pileta** cocina\n2. **Zócalo** baño");
    expect(h).toContain("<ol");
    expect(h).toContain("<strong>Pileta</strong>");
    expect(h).not.toContain("**");
  });
  it("tabla pasa a filas legibles", () => {
    const h = html("| Pieza | m² |\n|---|---|\n| Isla | 2.0 |");
    expect(h).toContain("Pieza · m²");
    expect(h).toContain("Isla · 2.0");
    expect(h).not.toContain("---");
  });
  it("títulos markdown salen en negrita", () => {
    expect(html("## Resumen")).toContain("<strong>Resumen</strong>");
  });
  it("el HTML crudo sale escapado", () => {
    const h = html('<img src=x onerror="alert(1)"> **hola**');
    expect(h).not.toContain("<img");
    expect(h).toContain("&lt;img");
  });
  it("saltos de línea se conservan", () => {
    expect(html("a\nb")).toContain("<br/>");
  });
  it("texto vacío no rompe", () => {
    expect(html("")).toBe("");
  });
});
