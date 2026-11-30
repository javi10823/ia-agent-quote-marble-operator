/**
 * Ajusta la hoja A4 de la vista previa al ancho disponible.
 *
 * La hoja mide 595 px fijos; cuando la columna es más angosta (ventana chica, panel lateral
 * abierto) se cortaba por la derecha («Forma de pago 50% anticipo · Contr…»). Acá se mide el
 * ancho real y la hoja se achica en proporción, sin cortarse.
 */
"use client";

import { useLayoutEffect, useRef, useState } from "react";

const SHEET_W = 595;
const SHEET_H = 842;

export function PdfFit({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setScale(Math.max(0.3, Math.min(1, el.clientWidth / SHEET_W)));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return (
    <div ref={ref} style={{ width: "100%", minWidth: 0 }} data-testid="pdf-fit" data-scale={scale.toFixed(2)}>
      <div style={{ width: SHEET_W * scale, height: SHEET_H * scale, margin: "0 auto" }}>
        <div
          style={{
            width: SHEET_W,
            height: SHEET_H,
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
        >
          {children}
        </div>
      </div>
    </div>
  );
}
