/**
 * Nombre de la pieza, editable en el lugar: clic → campo de texto, Enter/Tab/blur guarda,
 * Esc cancela. Antes el nombre no se podía cambiar.
 */
"use client";

import { useEffect, useRef, useState } from "react";

interface Props {
  value: string;
  testId: string;
  onCommit: (value: string) => void;
}

export function PieceName({ value, testId, onCommit }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [editing]);

  useEffect(() => {
    if (!editing) setDraft(value);
  }, [value, editing]);

  function commit() {
    setEditing(false);
    const next = draft.trim();
    if (!next || next === value) {
      setDraft(value);
      return;
    }
    onCommit(next);
  }

  if (editing) {
    return (
      <input
        ref={inputRef}
        className="input piece-name-input"
        value={draft}
        maxLength={200}
        aria-label="Nombre de la pieza"
        data-testid={`${testId}-input`}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === "Tab") {
            if (e.key === "Enter") e.preventDefault();
            commit();
          } else if (e.key === "Escape") {
            e.preventDefault();
            setDraft(value);
            setEditing(false);
          }
        }}
      />
    );
  }
  return (
    <span
      className="piece-name value-clickable"
      role="button"
      tabIndex={0}
      title="Tocá para cambiar el nombre"
      data-testid={`${testId}-value`}
      onClick={() => setEditing(true)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          setEditing(true);
        }
      }}
    >
      {value}
    </span>
  );
}
