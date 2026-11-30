/**
 * Fila de una pieza del despiece (mockups 04/05/06).
 *
 * Columnas (grid `.cols-despiece`): # · Pieza · Largo · Ancho · Cant. ·
 * m² unit. · m² total · acciones.
 *
 * - Largo/Ancho/Cant. son `PieceCell` editables (Tab/Enter/Esc).
 * - m² unit/total son derivados (read-only) de las dimensiones actuales.
 * - Las dimensiones se guardan en mm; la tabla muestra cm (mm/10).
 * - Highlight `.edited` por celda comparando contra el valor inicial de la
 *   sesión; piezas `AGREGADO_MANUAL` muestran todas las celdas en púrpura.
 */
"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { pieceM2Total, pieceM2Unit, type Piece } from "@/lib/api";
import { PieceCell } from "./PieceCell";
import { PieceChatButton } from "./PieceChatButton";
import { PieceName } from "./PieceName";
import { displayPieceNumber } from "@/lib/pieceNumber";

interface Props {
  piece: Piece;
  focused: boolean;
  /** Sprint 3 error-states (mockup 17) · cuando true, fila marca
   * `.row-chat-ref` + label "↳ chat referido a esta pieza". Distinto de
   * `focused` (que es el chat focused mode) · esta es ref desde chat scoped
   * del paso completo a una pieza específica del preset flagged. */
  chatRef?: boolean;
  onUpdate: (pieceId: string, partial: Partial<Piece>) => void;
  onDelete: (pieceId: string) => void;
  onOpenChat: (pieceId: string) => void;
}

const RESET_BTN: React.CSSProperties = {
  background: "transparent",
  border: "none",
  color: "inherit",
  font: "inherit",
  cursor: "pointer",
  padding: 0,
  lineHeight: 1,
};

export function PieceRow({
  piece,
  focused,
  chatRef = false,
  onUpdate,
  onDelete,
  onOpenChat,
}: Props) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [menuPos, setMenuPos] = useState<React.CSSProperties>({});
  const menuBtnRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  // Lo que ve el operador: el nombre de la pieza, no el id interno ("t2").
  const name = piece.label || piece.id;

  // Valores iniciales de la sesión para resaltar celdas tocadas.
  const initial = useRef({
    largo: piece.width_mm / 10,
    ancho: piece.depth_mm / 10,
    cant: piece.quantity,
  });

  const isManual = piece.origin === "AGREGADO_MANUAL";
  const isEdited = piece.edited === true || piece.origin === "EDITADO" || isManual;

  const largoCm = piece.width_mm / 10;
  const anchoCm = piece.depth_mm / 10;

  const rowCls = [
    "row",
    isEdited ? "row-edited" : "",
    isManual ? "row-manual" : "",
    focused || chatRef ? "row-chat-ref" : "",
  ]
    .filter(Boolean)
    .join(" ");

  function closeMenu() {
    setMenuOpen(false);
    setConfirmDelete(false);
  }

  // La tabla tiene overflow oculto: un menú absoluto dentro de la fila se corta en las
  // últimas filas. Se posiciona fijo respecto del botón: hacia abajo si entra, hacia arriba si
  // no, y si no entra ni arriba ni abajo se apoya contra el borde de la ventana. Usa la altura
  // REAL del menú (una estimación fija lo dejaba afuera: «Eliminar pieza» quedaba fuera de pantalla).
  function computeMenuPos(menuH: number): React.CSSProperties | null {
    const rect = menuBtnRef.current?.getBoundingClientRect();
    if (!rect) return null;
    const MARGIN = 8;
    const fitsBelow = menuH <= window.innerHeight - rect.bottom - MARGIN;
    const fitsAbove = menuH <= rect.top - MARGIN;
    // Preferencia: debajo del botón; si no entra, encima; si no, contra el borde de la ventana.
    const wanted = fitsBelow ? rect.bottom + 4 : fitsAbove ? rect.top - 4 - menuH : window.innerHeight;
    // Siempre entero dentro de la ventana, aunque el botón esté pegado al borde o fuera de pantalla.
    const top = Math.min(Math.max(MARGIN, wanted), window.innerHeight - menuH - MARGIN);
    return {
      position: "fixed",
      margin: 0,
      zIndex: 60,
      top,
      right: Math.max(MARGIN, window.innerWidth - rect.right),
    };
  }

  function currentMenuHeight(): number {
    return menuRef.current?.offsetHeight ?? 230; // primera pasada: estimación; después, la real
  }

  function openMenu() {
    const pos = computeMenuPos(currentMenuHeight());
    if (pos) setMenuPos(pos);
    setMenuOpen(true);
  }

  // Ya abierto (y cuando cambia el contenido, ej. «¿Confirmar?»): se re-acomoda con la altura real.
  useLayoutEffect(() => {
    if (!menuOpen) return;
    const pos = computeMenuPos(currentMenuHeight());
    if (pos) setMenuPos(pos);
    // computeMenuPos solo lee refs y el tamaño de la ventana.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [menuOpen, confirmDelete]);

  // Con la tabla scrolleando, el menú sigue al botón (no se cierra: cerrarlo con cada scroll
  // rompía hasta el clic en "Eliminar pieza", porque el propio clic hace scroll).
  useEffect(() => {
    if (!menuOpen) return;
    const follow = () => {
      const pos = computeMenuPos(currentMenuHeight());
      if (pos) setMenuPos(pos);
    };
    window.addEventListener("scroll", follow, true);
    window.addEventListener("resize", follow);
    return () => {
      window.removeEventListener("scroll", follow, true);
      window.removeEventListener("resize", follow);
    };
    // computeMenuPos solo lee el ref del botón y el tamaño de la ventana.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [menuOpen]);

  return (
    <div
      className={rowCls}
      data-testid={`piece-row-${piece.id}`}
      data-origin={piece.origin}
      data-edited={isEdited}
    >
      <div className="cell" title={piece.id}>{displayPieceNumber(piece.id)}</div>

      <div className="cell label-cell">
        <PieceName
          value={piece.label}
          testId={`piece-name-${piece.id}`}
          onCommit={(label) => onUpdate(piece.id, { label })}
        />
        {isEdited && (
          <span className="k k-edited" data-testid={`piece-edited-chip-${piece.id}`}>
            EDITADO
          </span>
        )}
        {piece.needs_review && !isEdited && (
          <span
            className="k k-review"
            title={piece.review_reason ?? "Verificá esta medida contra el plano"}
            data-testid={`piece-review-chip-${piece.id}`}
          >
            VERIFICAR
          </span>
        )}
        {(piece.sublabel || (piece.detected_symbols && piece.detected_symbols.length > 0)) && (
          <span className="sub">
            {piece.sublabel}
            {piece.detected_symbols?.map((s, i) => (
              <span className="det-sym" key={`${s.src}-${i}`}>
                <span className="src">{s.src}</span>
                <span className="arrow">→</span>
                <span className="out">{s.out}</span>
              </span>
            ))}
          </span>
        )}
        {focused && <span className="sub sub-chat-ref">↳ chat enfocado aquí</span>}
        {!focused && chatRef && (
          <span className="sub sub-chat-ref" data-testid={`row-chat-ref-${piece.id}`}>
            ↳ chat referido a esta pieza
          </span>
        )}
      </div>

      <PieceCell
        value={largoCm}
        edited={isManual || largoCm !== initial.current.largo}
        testId={`piece-largo-${piece.id}`}
        onCommit={(cm) => onUpdate(piece.id, { width_mm: Math.round(cm * 10) })}
      />
      <PieceCell
        value={anchoCm}
        edited={isManual || anchoCm !== initial.current.ancho}
        testId={`piece-ancho-${piece.id}`}
        onCommit={(cm) => onUpdate(piece.id, { depth_mm: Math.round(cm * 10) })}
      />
      <PieceCell
        value={piece.quantity}
        edited={isManual || piece.quantity !== initial.current.cant}
        testId={`piece-cant-${piece.id}`}
        integer
        onCommit={(qty) => onUpdate(piece.id, { quantity: qty })}
      />

      <div className="cell num" data-testid={`piece-m2unit-${piece.id}`}>
        {pieceM2Unit(piece).toFixed(2)}
      </div>
      <div className="cell num" data-testid={`piece-m2total-${piece.id}`}>
        {pieceM2Total(piece).toFixed(2)}
      </div>

      <div className="cell action regen-wrap">
        <button
          type="button"
          style={RESET_BTN}
          ref={menuBtnRef}
          aria-label={`acciones de ${name}`}
          data-testid={`piece-menu-${piece.id}`}
          onClick={() => (menuOpen ? closeMenu() : openMenu())}
        >
          ⋯
        </button>
        {menuOpen && (
          <div className="regen-menu open" role="menu" style={menuPos} ref={menuRef}>
            <PieceChatButton
              pieceId={piece.id}
              label={name}
              onOpen={() => {
                onOpenChat(piece.id);
                closeMenu();
              }}
            />
            {(piece.type === "zocalo" || piece.type === "alzada") && (
              <div
                className="item"
                role="button"
                tabIndex={0}
                data-testid={`piece-type-${piece.id}`}
                onClick={() => {
                  onUpdate(piece.id, { type: piece.type === "alzada" ? "zocalo" : "alzada" });
                  closeMenu();
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onUpdate(piece.id, { type: piece.type === "alzada" ? "zocalo" : "alzada" });
                    closeMenu();
                  }
                }}
              >
                {piece.type === "alzada" ? "Cambiar a zócalo" : "Cambiar a alzada"}
                <span className="desc">cambia cómo se cobra y si admite tomas</span>
              </div>
            )}
            {!confirmDelete ? (
              <div
                className="item danger"
                role="button"
                tabIndex={0}
                data-testid={`piece-delete-${piece.id}`}
                onClick={() => setConfirmDelete(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setConfirmDelete(true);
                  }
                }}
              >
                Eliminar pieza
                <span className="desc">se quita del despiece</span>
              </div>
            ) : (
              <div
                className="item danger"
                role="button"
                tabIndex={0}
                data-testid={`piece-delete-confirm-${piece.id}`}
                onClick={() => {
                  onDelete(piece.id);
                  closeMenu();
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onDelete(piece.id);
                    closeMenu();
                  }
                }}
              >
                ¿Confirmar? eliminar {name}
                <span className="desc">esta acción no se puede deshacer</span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
