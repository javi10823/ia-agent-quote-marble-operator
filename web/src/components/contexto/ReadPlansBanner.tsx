/**
 * Pedidos del chatbot con planos adjuntos y sin cálculo: «Leer planos» le pide a Valentina que
 * lea los PDF/imágenes que el cliente subió en el chat (no busca en Gmail ni le pide nada al cliente).
 * Tarda alrededor de un minuto; cuando termina, recarga el pedido con piezas y cálculo.
 */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getPlansStatus, readPlans } from "@/lib/api";

const POLL_MS = 6000;
const MAX_WAIT_MS = 5 * 60 * 1000;

export function ReadPlansBanner({ quoteId }: { quoteId: string }) {
  const [files, setFiles] = useState(0);
  const [phase, setPhase] = useState<"idle" | "reading" | "failed">("idle");
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const stop = () => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
  };

  useEffect(() => {
    let off = false;
    getPlansStatus(quoteId)
      .then((s) => {
        if (!off && !s.hasCalc) setFiles(s.files);
      })
      .catch(() => {});
    return () => {
      off = true;
      stop();
    };
  }, [quoteId]);

  const start = useCallback(async () => {
    setError(null);
    setPhase("reading");
    try {
      await readPlans(quoteId);
    } catch (e) {
      setPhase("failed");
      setError(e instanceof Error ? e.message : "No se pudo leer los planos.");
      return;
    }
    const t0 = Date.now();
    timer.current = setInterval(async () => {
      try {
        const s = await getPlansStatus(quoteId);
        if (s.hasCalc) {
          stop();
          window.location.reload();
          return;
        }
      } catch {
        /* se reintenta en el próximo ciclo */
      }
      if (Date.now() - t0 > MAX_WAIT_MS) {
        stop();
        setPhase("failed");
        setError(
          "Valentina no pudo armar el cálculo con esos planos. Cargá las piezas a mano o probá de nuevo.",
        );
      }
    }, POLL_MS);
  }, [quoteId]);

  if (files === 0) return null;

  return (
    <div
      data-testid="read-plans-banner"
      style={{
        display: "flex",
        flexWrap: "wrap",
        gap: 12,
        alignItems: "center",
        justifyContent: "space-between",
        padding: "12px 14px",
        marginBottom: 16,
        border: "1px solid var(--line)",
        borderRadius: 10,
        background: "var(--surface)",
      }}
    >
      <div style={{ fontSize: 13, minWidth: 220, flex: 1 }}>
        {phase === "reading" ? (
          <span role="status">
            Valentina está leyendo los planos… puede tardar un minuto. No cierres esta pantalla.
          </span>
        ) : (
          <>
            El cliente adjuntó{" "}
            <strong>
              {files} plano{files === 1 ? "" : "s"}
            </strong>{" "}
            y todavía no se leyeron: faltan las medidas.
            {error && (
              <div role="alert" style={{ color: "var(--error)", marginTop: 4 }}>
                {error}
              </div>
            )}
          </>
        )}
      </div>
      <button
        type="button"
        className="btn primary"
        onClick={start}
        disabled={phase === "reading"}
        data-testid="read-plans-btn"
      >
        {phase === "reading" ? "Leyendo…" : phase === "failed" ? "Probar de nuevo" : "Leer planos"}
      </button>
    </div>
  );
}
