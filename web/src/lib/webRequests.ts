/**
 * Pedidos del chatbot: lo que el cliente carga en la web pública entra como PEDIDO (a revisar),
 * no como presupuesto. Es un pedido mientras viene de la web, nadie del equipo lo abrió
 * y todavía no se generó el PDF. Al abrirlo (se marca como leído) pasa a ser un presupuesto normal.
 */
import type { DashboardQuote } from "./api";

export function isWebRequest(q: Pick<DashboardQuote, "id" | "source" | "isRead" | "status">): boolean {
  const fromWeb = q.source === "web" || (q.source === undefined && q.id.startsWith("web-"));
  return fromWeb && q.isRead === false && (q.status === "pending" || q.status === "draft");
}
