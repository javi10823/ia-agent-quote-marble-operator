/**
 * Piezas comunes de los flujos con backend REAL de test (playwright.backend-real.config.ts).
 *
 * El usuario y la contraseña son constantes INVENTADAS, solo para la base SQLite descartable que levanta
 * api/tests/golden/servidor_e2e.py en 127.0.0.1. No son credenciales de nada real.
 */
import { expect, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";

export const USUARIO_TEST = "usuario-e2e";
export const CLAVE_TEST = "clave-e2e-solo-test-1234";
export const API = "http://127.0.0.1:8765";
export const WEB = "http://127.0.0.1:3187";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

export const BRIEF_UNA_LINEA =
  "cocina 2,60 x 0,60 e isla 2 x 1 en silestone blanco norte y baño vanitory 1,20 x 0,50 en granito negro brasil, en rosario";

/** Respuestas del Paso 2 del caso (mismas que tests/golden/flujo.py): clave de ambiente -> {pregunta: opción}. */
export const PASO2 = {
  cocina: { pileta: "Empotrada", zocalo: "Sí, 5 cm", anafe: "Sí", borde: "Regrueso" },
  isla: { pileta: "No lleva", anafe: "No", borde: "No lleva" },
  bano: { pileta: "De apoyo", zocalo: "No lleva" },
} as const;

/** Arma los cassettes del test en el servidor y limpia su estado (rate limits, faltas). */
export async function iniciarServidor(request: APIRequestContext, cassettes: string[]) {
  const r = await request.post(`${API}/__e2e/inicio`, { data: { cassettes } });
  expect(r.ok(), await r.text()).toBeTruthy();
}

/** El servidor anota cada falta/sobra de cassette, acceso a la red o clave sin consumir: tiene que estar vacío. */
export async function reporteDelServidor(request: APIRequestContext) {
  const r = await request.get(`${API}/__e2e/reporte`);
  expect(r.ok()).toBeTruthy();
  return (await r.json()) as { incidentes: string[]; catalogos_sin_congelar: string[] };
}

export async function exigirReporteVacio(request: APIRequestContext, testInfo: TestInfo) {
  const rep = await reporteDelServidor(request);
  if (rep.incidentes.length || rep.catalogos_sin_congelar.length) {
    await testInfo.attach("reporte-del-servidor", { body: JSON.stringify(rep, null, 2), contentType: "application/json" });
  }
  expect(rep.incidentes, "el doble del modelo/red vio problemas").toEqual([]);
  expect(rep.catalogos_sin_congelar, "catálogos pedidos sin congelar").toEqual([]);
}

export async function login(page: Page) {
  await page.goto("/login");
  await page.getByPlaceholder("tu usuario").fill(USUARIO_TEST);
  await page.getByPlaceholder("••••••••").fill(CLAVE_TEST);
  const respuesta = page.waitForResponse((r) => r.url().endsWith("/api/auth/login") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Entrar" }).click();
  expect((await respuesta).status()).toBe(200);
  await page.waitForURL(`${WEB}/`, { timeout: 15_000 });
}

/**
 * GET a la API desde la propia página (fetch con la cookie del navegador), igual que la pantalla.
 * No se usa `page.request`: su jar no manda cookies Secure a http://127.0.0.1.
 */
export async function api<T = any>(page: Page, ruta: string): Promise<T> {
  const r = await page.evaluate(async (url) => {
    const res = await fetch(url, { credentials: "include" });
    return { status: res.status, texto: await res.text() };
  }, `${API}${ruta}`);
  expect(r.status, `GET ${ruta}: ${r.texto.slice(0, 200)}`).toBe(200);
  return JSON.parse(r.texto) as T;
}

export function idDeUrl(url: string): string {
  const m = new RegExp(`/quotes/(${UUID})/`).exec(url);
  if (!m) throw new Error(`la URL no trae un id de presupuesto: ${url}`);
  return m[1];
}

export const reUrl = (suffix: string, id?: string) => new RegExp(`/quotes/${id ?? UUID}/${suffix}`);

/** Pantalla de brief: chips + brief de UNA línea, como el operador; termina en la pantalla de contexto. */
export async function crearPedidoDesdeBrief(page: Page): Promise<string> {
  await page.goto("/quotes/new");
  await page.getByTestId("brief-chip-cliente-input").fill("Cliente Prueba");
  await page.getByTestId("brief-chip-plazo-input").fill("30 días");
  const texto = page.getByTestId("brief-text");
  await texto.fill(BRIEF_UNA_LINEA);
  expect(await texto.inputValue()).not.toContain("\n");
  await page.getByTestId("brief-submit").click();
  await page.waitForURL(reUrl("contexto"), { timeout: 60_000 });
  return idDeUrl(page.url());
}

/** Paso 2 por la pantalla: una opción por clic; cada una guarda con un PATCH al pedido. */
export async function responderPaso2(page: Page) {
  for (const [clave, respuestas] of Object.entries(PASO2)) {
    await page.getByTestId(`riel-${clave}`).click();
    for (const [pregunta, valor] of Object.entries(respuestas)) {
      const opcion = page.getByTestId(`opcion-${clave}.${pregunta}-${valor}`);
      const guardado = page.waitForResponse(
        (r) => /\/pedido(\?|$)/.test(r.url()) && r.request().method() === "PATCH",
      );
      await opcion.click();
      expect((await guardado).ok()).toBeTruthy();
      await expect(opcion).toHaveAttribute("aria-pressed", "true");
    }
  }
}

export type Linea = { label: string; qty: number; unitPrice: number; total: number; section?: string; deleted?: boolean };

/** La línea del cálculo cuyo rótulo contiene `texto` (sin distinguir mayúsculas), como flujo.linea del golden. */
export function linea(calc: { lines: Linea[] }, texto: string): Linea | undefined {
  return calc.lines.find((l) => l.label.toLowerCase().includes(texto.toLowerCase()) && !l.deleted);
}

export const calculoDe = (page: Page, id: string) => api<{ lines: Linea[]; totals: any; merma: any }>(page, `/api/quotes/${id}/calculation`);
export const pedidoDe = (page: Page, raiz: string) => api<any>(page, `/api/quotes/${raiz}/pedido`);

/** {letra: id} de los presupuestos del pedido. */
export function letras(ped: any): Record<string, string> {
  const out: Record<string, string> = {};
  for (const e of ped.ambientes) for (const p of e.presupuestos) out[p.letra] = p.id;
  return out;
}

/** Foto del presupuesto para comparar «antes y después»: el cálculo y el presupuesto guardado, sin campos de reloj. */
export async function fotoDe(page: Page, id: string) {
  const q = await api<any>(page, `/api/quotes/${id}`);
  const guardado = Object.fromEntries(
    ["client_name", "project", "material", "localidad", "total_ars", "total_usd", "status", "quote_breakdown"].map((k) => [k, q[k]]),
  );
  return { calculo: await api(page, `/api/quotes/${id}/calculation`), guardado };
}

/** Pasos 1-7 del flujo A (sin las aserciones de cada pantalla): deja A y B calculados. Devuelve {raiz, ids}. */
export async function llevarPedidoAlCalculo(page: Page) {
  await login(page);
  const raiz = await crearPedidoDesdeBrief(page);
  const ids = letras(await pedidoDe(page, raiz));
  await responderPaso2(page);
  await page.getByTestId("riel-revisar").click();
  await expect(page.getByTestId("confirmar-pedido")).toBeEnabled();
  await page.getByTestId("confirmar-pedido").click();
  await page.waitForURL(reUrl("despiece", ids.A), { timeout: 60_000 });
  await page.getByTestId("confirm-despiece").click();
  await page.waitForURL(reUrl("calculo", ids.A), { timeout: 60_000 });
  await page.goto(`/quotes/${ids.B}/despiece`);
  await expect(page.getByTestId("despiece-summary")).toContainText("1 piezas · 0.60 m²");
  await page.getByTestId("confirm-despiece").click();
  await page.waitForURL(reUrl("calculo", ids.B), { timeout: 60_000 });
  return { raiz, ids };
}

/** El operador vuelve a la cocina de A, pone el borde en «No lleva», reconfirma y confirma el despiece nuevo. */
export async function sacarElRegrueso(page: Page, idA: string) {
  await page.goto(`/quotes/${idA}/contexto?amb=cocina`);
  await page.getByTestId("riel-cocina").click();
  const opcion = page.getByTestId("opcion-cocina.borde-No lleva");
  const guardado = page.waitForResponse((r) => /\/pedido(\?|$)/.test(r.url()) && r.request().method() === "PATCH");
  await opcion.click();
  expect((await guardado).ok()).toBeTruthy();
  await expect(opcion).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("riel-revisar").click();
  await expect(page.getByTestId("confirmar-pedido")).toBeEnabled();
  await page.getByTestId("confirmar-pedido").click();
  await page.waitForURL(reUrl("despiece", idA), { timeout: 60_000 });
  await expect(page.getByTestId("despiece-summary")).toContainText("3 piezas · 3.69 m²");
  await expect(page.getByText("Regrueso frente")).toHaveCount(0);
  await page.getByTestId("confirm-despiece").click();
  await page.waitForURL(reUrl("calculo", idA), { timeout: 60_000 });
}
