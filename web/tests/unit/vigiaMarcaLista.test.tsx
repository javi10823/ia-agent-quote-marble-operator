import React from "react";
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { adaptListItem } from "@/lib/api/real";
import { VigiaMarca } from "@/components/dashboard/VigiaMarca";

const base = {
  id: "q1",
  client_name: "C",
  project: "P",
  material: "Silestone",
  total_ars: 1000,
  total_usd: null,
  status: "draft",
  created_at: "2026-12-01T00:00:00Z",
};

describe("adaptListItem · marca del vigía", () => {
  it("con n > 0 trae la cantidad y el primer texto", () => {
    const q = adaptListItem({ ...base, vigia: { n: 2, textos: ["uno", "dos"], at: "x" } });
    expect(q.alertas).toBe(2);
    expect(q.alertasTexto).toBe("uno");
  });
  it("con n = 0, null o sin el campo no hay alertas", () => {
    expect(adaptListItem({ ...base, vigia: { n: 0, textos: [] } }).alertas).toBeUndefined();
    expect(adaptListItem({ ...base, vigia: null }).alertas).toBeUndefined();
    expect(adaptListItem({ ...base }).alertas).toBeUndefined();
  });
});

describe("VigiaMarca", () => {
  it("se ve solo si hay avisos, con el primer texto de título", () => {
    const html = renderToStaticMarkup(
      <VigiaMarca quote={{ id: "q1", alertas: 1, alertasTexto: "Revisá X" }} />,
    );
    expect(html).toContain('data-testid="vigia-marca-q1"');
    expect(html).toContain('title="Revisá X"');
    expect(renderToStaticMarkup(<VigiaMarca quote={{ id: "q1", alertas: 0 }} />)).toBe("");
  });
});
