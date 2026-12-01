/** «Tel: 3415550101 · Email: a@b.com» (o cualquier texto con un teléfono y/o un email) → campos del presupuesto. */
export function parseContact(text: string): { client_phone?: string; client_email?: string } | null {
  const email = text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/)?.[0];
  const rest = email ? text.replace(email, " ") : text;
  const phone = rest.match(/\+?\d[\d\s().-]{6,}\d/)?.[0]?.replace(/\s+/g, " ").trim();
  if (!email && !phone) return null;
  return { ...(phone ? { client_phone: phone } : {}), ...(email ? { client_email: email.toLowerCase() } : {}) };
}
