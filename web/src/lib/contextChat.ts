/**
 * Texto que se precarga en el chat de Valentina al tocar «corregir con Valentina» en una fila del
 * Contexto. Nombra el campo y su valor actual para que ella sepa exactamente qué dato se corrige.
 */
export function fieldChatDraft(label: string, displayValue: string): string {
  const hoy = displayValue && displayValue.trim() && displayValue.trim() !== "—" ? displayValue.trim() : "sin dato";
  return `Quiero corregir «${label}» (hoy figura: ${hoy}). Debería ser: `;
}
