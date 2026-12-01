/**
 * Botón "Conectar Gmail" de la bandeja de entrada.
 * Conecta la casilla donde llegan los pedidos (permiso de solo lectura, revocable).
 * Los resultados vuelven en `?gmail=conectado|cancelado|permisos|error`.
 */
"use client";

import { useCallback, useEffect, useState } from "react";
import { disconnectGmail, getGmailConnectUrl, getGmailStatus, type GmailStatus } from "@/lib/api";

const RESULT_TEXT: Record<string, string> = {
  conectado: "Gmail conectado.",
  cancelado: "No se conectó Gmail: cancelaste el permiso.",
  permisos: "No se conectó: hace falta aceptar el permiso de lectura de Gmail.",
  error: "No se pudo conectar Gmail. Probá de nuevo.",
};

export function GmailConnect() {
  const [status, setStatus] = useState<GmailStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await getGmailStatus());
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const params = new URLSearchParams(window.location.search);
    const result = params.get("gmail");
    if (result) {
      setMessage(RESULT_TEXT[result] ?? null);
      params.delete("gmail");
      const qs = params.toString();
      window.history.replaceState(null, "", window.location.pathname + (qs ? `?${qs}` : ""));
    }
  }, [refresh]);

  const connect = async () => {
    setBusy(true);
    try {
      window.location.href = await getGmailConnectUrl();
    } catch {
      setMessage("Gmail todavía no está configurado en el servidor. Avisale a Javi.");
      setBusy(false);
    }
  };

  const disconnect = async () => {
    if (!window.confirm("¿Desconectar Gmail? Dejo de buscar pedidos nuevos en esa casilla.")) return;
    setBusy(true);
    try {
      await disconnectGmail();
      setMessage("Gmail desconectado.");
    } finally {
      await refresh();
      setBusy(false);
    }
  };

  if (!status) return null;

  return (
    <div data-testid="gmail-connect" style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, flexWrap: "wrap" }}>
      {status.connected ? (
        <>
          <span style={{ color: "var(--ink-soft)" }} data-testid="gmail-connected">
            Gmail conectado · <strong>{status.email}</strong>
          </span>
          <button type="button" className="btn ghost sm" onClick={disconnect} disabled={busy}>
            Desconectar
          </button>
        </>
      ) : (
        <button type="button" className="btn ghost sm" onClick={connect} disabled={busy} data-testid="gmail-connect-btn">
          Conectar Gmail
        </button>
      )}
      {message && (
        <span role="status" style={{ color: "var(--ink-soft)" }} data-testid="gmail-message">
          {message}
        </span>
      )}
    </div>
  );
}
