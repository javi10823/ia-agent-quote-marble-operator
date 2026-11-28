/**
 * Pregunta de un clic tras corregir el despiece: ¿por qué? No bloquea nada y se
 * puede omitir. Las respuestas muestran dónde se equivoca más la IA.
 */
"use client";

import {
  CORRECTION_PROMPT,
  CORRECTION_REASONS,
  type CorrectionAction,
} from "@/lib/despieceReasons";

interface Props {
  action: CorrectionAction;
  pieceLabel: string;
  onPick: (reasonCode: string) => void;
  onDismiss: () => void;
}

export function CorrectionReason({ action, pieceLabel, onPick, onDismiss }: Props) {
  return (
    <div className="correction-reason" role="status" data-testid="correction-reason">
      <span className="text">
        <em>{pieceLabel}</em> · {CORRECTION_PROMPT[action]}
      </span>
      <span className="chips">
        {CORRECTION_REASONS[action].map((r) => (
          <button
            key={r.code}
            type="button"
            className="btn ghost sm"
            onClick={() => onPick(r.code)}
            data-testid={`correction-reason-${r.code}`}
          >
            {r.label}
          </button>
        ))}
        <button
          type="button"
          className="btn ghost sm"
          onClick={onDismiss}
          data-testid="correction-reason-skip"
        >
          Omitir
        </button>
      </span>
    </div>
  );
}
