/**
 * Motivos de un clic con que el operador explica por qué corrigió el despiece.
 * Espejo de `correction_feedback.REASONS` del backend (se validan allá).
 */
export type CorrectionAction = "edit" | "add" | "delete" | "calc_edit" | "calc_delete";

export interface CorrectionReason {
  code: string;
  label: string;
}

export const CORRECTION_REASONS: Record<CorrectionAction, CorrectionReason[]> = {
  edit: [
    { code: "no_estaba_en_plano", label: "No estaba en el plano" },
    { code: "leyo_mal", label: "La IA leyó mal la cota" },
    { code: "cliente_cambio", label: "El cliente cambió la medida" },
    { code: "otro", label: "Otro" },
  ],
  add: [
    { code: "ia_no_la_vio", label: "La IA no la vio" },
    { code: "faltaba_en_plano", label: "Faltaba en el plano / brief" },
    { code: "cliente_agrego", label: "El cliente la agregó" },
    { code: "otro", label: "Otro" },
  ],
  calc_edit: [
    { code: "precio_distinto", label: "El precio acordado es distinto" },
    { code: "calculo_mal", label: "El sistema calculó mal" },
    { code: "cliente_cambio", label: "El cliente cambió lo pedido" },
    { code: "otro", label: "Otro" },
  ],
  calc_delete: [
    { code: "no_aplica", label: "No aplica a esta obra" },
    { code: "duplicada", label: "Estaba duplicada" },
    { code: "no_se_cobra", label: "No se cobra / bonificado" },
    { code: "otro", label: "Otro" },
  ],
  delete: [
    { code: "no_existe_en_plano", label: "No existe en el plano" },
    { code: "duplicada", label: "Estaba duplicada" },
    { code: "no_se_cotiza", label: "No se cotiza" },
    { code: "otro", label: "Otro" },
  ],
};

export const CORRECTION_PROMPT: Record<CorrectionAction, string> = {
  edit: "Corregiste una medida. ¿Por qué?",
  add: "Agregaste una pieza. ¿Por qué faltaba?",
  delete: "Borraste una pieza. ¿Por qué?",
  calc_edit: "Corregiste una línea del cálculo. ¿Por qué?",
  calc_delete: "Eliminaste una línea del cálculo. ¿Por qué?",
};
