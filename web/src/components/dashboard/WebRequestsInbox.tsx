/**
 * Pedidos del chatbot: lo que cargan los clientes desde la web entra acá, para que el equipo
 * lo revise. «Abrir pedido» lo marca como visto y lo convierte en presupuesto a revisar;
 * «Descartar» lo borra (los archivos de Drive no se tocan).
 */
"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { deleteQuotes, markQuoteRead, type DashboardQuote } from "@/lib/api";
import { entryPath } from "@/lib/quoteProgress";

export function WebRequestsInbox({
  requests,
  onChanged,
}: {
  requests: DashboardQuote[];
  onChanged: () => void;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  if (requests.length === 0) return null;

  const open = async (q: DashboardQuote) => {
    setBusy(q.id);
    setNote(null);
    try {
      await markQuoteRead(q.id);
    } catch {
      /* si falla el marcado igual se abre: el pedido sigue en la bandeja hasta la próxima vez */
    }
    router.push(entryPath(q));
  };

  const discard = async (q: DashboardQuote) => {
    if (
      !window.confirm(
        `¿Descartar el pedido de ${q.client}? Se borra del sistema (los archivos de Drive quedan).`,
      )
    )
      return;
    setBusy(q.id);
    const r = await deleteQuotes([q.id]);
    setBusy(null);
    if (r.failed.length > 0) setNote("No se pudo descartar. Probá de nuevo.");
    onChanged();
  };

  return (
    <section data-testid="web-requests-inbox" className="review-sec">
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <div className="eyebrow">Pedidos del chatbot · {requests.length}</div>
        {note && (
          <span role="status" style={{ fontSize: 12, color: "var(--ink-soft)" }}>
            {note}
          </span>
        )}
      </div>
      <ul style={{ listStyle: "none", margin: "8px 0 0", padding: 0, display: "grid", gap: 8 }}>
        {requests.map((q) => (
          <li
            key={q.id}
            data-testid="web-request"
            className="review-item"
            style={{
              display: "flex",
              justifyContent: "space-between",
              gap: 12,
              alignItems: "flex-start",
              flexWrap: "wrap",
            }}
          >
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: 14 }}>
                <strong>{q.client}</strong>
                {q.material && q.material !== "—" ? ` · ${q.material}` : ""}
              </div>
              <div style={{ fontSize: 11, color: "var(--ink-mute)" }}>
                Nuevo desde la web · todavía no lo revisó nadie
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, flexShrink: 0 }}>
              <button
                type="button"
                className="btn sm"
                onClick={() => open(q)}
                disabled={busy !== null}
                data-testid="web-request-open"
              >
                {busy === q.id ? "Abriendo…" : "Abrir pedido"}
              </button>
              <button
                type="button"
                className="btn ghost sm"
                onClick={() => discard(q)}
                disabled={busy !== null}
              >
                Descartar
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
