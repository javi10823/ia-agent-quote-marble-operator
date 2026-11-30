// Corre el flujo por la API desde una pestaña del dominio de la API (Railway), ya con la sesión del operador.
// Pegar en javascript_tool; no bloquea: guarda el resultado en window.__run y se consulta después.
//   1) editar BRIEF / CLIENTE / AMBIENTE / PLAZO si hace falta (por defecto: el brief de referencia)
//   2) correr; esperar ~60-120 s; leer JSON.stringify(window.__run)
// NO genera PDF ni toca Drive. Borrar lo creado con DELETE /api/quotes/{id}?keep_drive=true.
window.__run = null;
(async () => {
  const BRIEF = `Obra en Funes (casa nueva). Con colocación y flete a Funes. Descuento 5% arquitecta.

COCINA en Silestone Blanco Norte 20mm:
- Mesada tramo 1: 3,20 x 0,62
- Mesada tramo 2: 2,10 x 0,62
- Zócalo trasero 5,30 ml x 0,07
- Alzada corrida 3,20 x 0,60 con 2 tomas de corriente
- Isla 2,40 x 1,10 con faldón de 2,40 x 0,20
- Pileta Johnson Luxor S171 bajo mesada (agujero y pegado) y anafe (1 agujero)
- Regrueso frente 6,50 ml

LAVADERO en Granito Gris Mara:
- Mesada 1,60 x 0,60 con zócalo 1,60 x 0,10
- Pileta Johnson O340L empotrada

BAÑO SUITE en Purastone Blanco Paloma 20mm:
- Mesada 1,40 x 0,50 con zócalo 1,40 x 0,10 y faldón 1,40 x 0,15
- Bacha de apoyo (agujero)`;
  const PREFIJO = "Cliente: Estudio Prueba - Arq. Laura Test · Ambiente: cocina con isla, lavadero y baño suite · Plazo: 30 días\n\n"; // igual que la pantalla
  const turn = async (id, msg) => { const f = new FormData(); f.append("message", msg); const r = await fetch(`/api/quotes/${id}/chat`, { method: "POST", credentials: "include", body: f }); return (await r.text()).length; };
  const get = async (u) => (await fetch(u, { credentials: "include" })).json();
  try {
    const q = await (await fetch("/api/quotes", { method: "POST", credentials: "include", headers: { "content-type": "application/json" }, body: "{}" })).json();
    const rep = { quote: q.id };
    await turn(q.id, PREFIJO + BRIEF);
    rep.despiece = (await get(`/api/quotes/${q.id}/pieces`));
    await turn(q.id, "[DUAL_READ_CONFIRMED]{}");
    let calc = await get(`/api/quotes/${q.id}/calculation`);
    if (calc.status === "pending") { await turn(q.id, "Confirmo las piezas y medidas. Seguí con el Paso 2."); calc = await get(`/api/quotes/${q.id}/calculation`); }
    const d = await get(`/api/quotes/${q.id}`);
    const b = d.quote_breakdown || {};
    rep.cliente = d.client_name; rep.proyecto = d.project; rep.material = d.material; rep.localidad = d.localidad;
    rep.calculo = { status: calc.status, material: b.material_name, m2: b.material_m2, piezas: (b.piece_details || []).map((p) => [p.description, p.largo, p.dim2, p.m2, p.quantity]), mo: (b.mo_items || []).map((m) => [m.description, m.quantity, m.total]), sinks: (b.sinks || []).map((s) => [s.name, s.quantity, s.unit_price]), skip_flete: b.skip_flete, total_ars: b.total_ars, total_usd: b.total_usd, warnings: b.warnings };
    window.__run = rep;
  } catch (e) { window.__run = { error: String(e) }; }
})();
"corriendo";
