/**
 * Bandeja de pedidos de la casilla de Gmail conectada.
 * "Revisar casilla" trae los mails nuevos; la IA marca cuáles parecen pedidos de
 * presupuesto y acá se listan. Todavía no crea presupuestos: eso es el paso siguiente.
 */
"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  createQuoteFromGmail,
  dismissGmailRequest,
  getGmailStatus,
  listGmailRequests,
  syncGmail,
  type GmailRequest,
} from "@/lib/api";

function formatDate(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("es-AR", { day: "numeric", month: "short" });
}

export function GmailInbox() {
  const [connected, setConnected] = useState(false);
  const [requests, setRequests] = useState<GmailRequest[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [creating, setCreating] = useState<string | null>(null);
  const router = useRouter();

  const load = useCallback(async () => {
    try {
      const status = await getGmailStatus();
      setConnected(status.connected);
      if (status.connected) setRequests(await listGmailRequests());
    } catch {
      setConnected(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const sync = async () => {
    setBusy(true);
    setNote(null);
    try {
      const r = await syncGmail();
      await load();
      const parts = [`Revisé ${r.revisados} mail${r.revisados === 1 ? "" : "s"}`];
      parts.push(r.pedidos_nuevos ? `${r.pedidos_nuevos} parecen pedidos` : "ninguno parece un pedido");
      if (r.pendientes) parts.push(`quedan ${r.pendientes} por revisar: volvé a tocar Revisar`);
      if (r.sin_clasificar) parts.push(`${r.sin_clasificar} no pude clasificarlos, se reintentan`);
      setNote(parts.join(" · "));
    } catch (e) {
      const code = (e as { code?: string }).code;
      setNote(
        code === "GMAIL_RECONNECT"
          ? "El permiso de Gmail venció: tocá Conectar Gmail de nuevo."
          : "No se pudo revisar Gmail. Probá de nuevo.",
      );
    } finally {
      setBusy(false);
    }
  };

  const dismiss = async (id: string) => {
    setRequests((prev) => prev.filter((r) => r.id !== id));
    try {
      await dismissGmailRequest(id);
    } catch {
      await load();
    }
  };

  const create = async (id: string) => {
    setCreating(id);
    setNote(null);
    try {
      const quoteId = await createQuoteFromGmail(id);
      router.push(`/quotes/${quoteId}/contexto`);
    } catch (e) {
      const code = (e as { code?: string }).code;
      setNote(
        code === "GMAIL_RECONNECT"
          ? "El permiso de Gmail venció: tocá Conectar Gmail de nuevo."
          : code === "BRIEF_UNCONFIRMED"
            ? "Se cortó la conexión antes de terminar. Reintentá: usa el mismo presupuesto, no crea otro."
            : "No se pudo armar el presupuesto desde el mail. Probá de nuevo.",
      );
      setCreating(null);
    }
  };

  if (!connected) return null;

  return (
    <section data-testid="gmail-inbox" className="review-sec">
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
        <div className="eyebrow">Pedidos en tu Gmail</div>
        <button type="button" className="btn ghost sm" onClick={sync} disabled={busy} data-testid="gmail-sync">
          {busy ? "Revisando…" : "Revisar casilla"}
        </button>
        {note && (
          <span role="status" style={{ fontSize: 12, color: "var(--ink-soft)" }} data-testid="gmail-sync-note">
            {note}
          </span>
        )}
      </div>
      {requests.length === 0 ? (
        <p style={{ fontSize: 13, color: "var(--ink-mute)", margin: "8px 0 0" }}>
          No hay pedidos nuevos. Tocá «Revisar casilla» para buscar.
        </p>
      ) : (
        <ul style={{ listStyle: "none", margin: "8px 0 0", padding: 0, display: "grid", gap: 8 }}>
          {requests.map((r) => (
            <li
              key={r.id}
              data-testid="gmail-request"
              className="gmail-req review-item"
              style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" }}
            >
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 14 }}>
                  <strong>{r.from_name || r.from_email}</strong> · {r.subject || "(sin asunto)"}
                </div>
                <div className="review-clamp" style={{ fontSize: 12, color: "var(--ink-soft)" }}>
                  {r.resumen || r.snippet}
                </div>
                <div style={{ fontSize: 11, color: "var(--ink-mute)" }}>
                  {formatDate(r.received_at)}
                  {r.attachments.length > 0 &&
                    ` · ${r.attachments.length} adjunto${r.attachments.length === 1 ? "" : "s"}: ${r.attachments
                      .map((a) => a.filename)
                      .join(", ")}`}
                </div>
              </div>
              <div className="gmail-req-actions" style={{ display: "flex", gap: 8, flexShrink: 0 }}>
                <button
                  type="button"
                  className="btn sm"
                  onClick={() => create(r.id)}
                  disabled={creating !== null}
                  data-testid="gmail-create-quote"
                >
                  {creating === r.id ? "Armando presupuesto… (puede tardar un minuto)" : "Crear presupuesto"}
                </button>
                <button type="button" className="btn ghost sm" onClick={() => dismiss(r.id)} disabled={creating !== null}>
                  Descartar
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
