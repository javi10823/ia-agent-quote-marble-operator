/**
 * E2E · corrección a mano del cálculo (paso 4): eliminar / cambiar precio / cantidad, marca de
 * "editada" con el valor calculado, deshacer y motivo de un clic.
 *
 * Gated como los demás "real wire": solo corre con `NEXT_PUBLIC_API_URL` seteado. El backend se
 * simula con `page.route()` con estado propio (el recálculo real lo cubren los tests de la API).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

test.skip(
  !process.env.NEXT_PUBLIC_API_URL,
  "requiere NEXT_PUBLIC_API_URL · default CI corre mocks",
);

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "";
const QID = "calc-edit-001";

type Line = {
  key: string;
  section: string;
  label: string;
  qty: number;
  qtyUnit: string;
  unitPrice: number;
  total: number;
  currency: string;
  edited: boolean;
  deleted: boolean;
  editedFields: string[];
  original: { qty: number; unitPrice: number; total: number };
};

const mk = (key: string, label: string, qty: number, unit: number): Line => ({
  key,
  section: "mo",
  label,
  qty,
  qtyUnit: "",
  unitPrice: unit,
  total: qty * unit,
  currency: "ARS",
  edited: false,
  deleted: false,
  editedFields: [],
  original: { qty, unitPrice: unit, total: qty * unit },
});

const initial = () => [mk("mo-0", "Colocación", 4, 1000), mk("mo-1", "Agujero de anafe", 1, 500)];

function response(lines: Line[]) {
  const total = lines.filter((l) => !l.deleted).reduce((a, l) => a + l.total, 0);
  const fmt = `$${total.toLocaleString("es-AR")},00`;
  return {
    quoteId: QID,
    status: "ok",
    bannerSummary: "✓ Calculado",
    bannerAdjustments: [],
    material: { rows: [], subtotal: "USD 0" },
    merma: { status: "na", chipLabel: "N/A" },
    labor: { rows: [], subtotal: fmt },
    piletas: { chipLabel: "—", variant: "na" },
    flete: { zona: "Rosario", qty: "—", basePrice: "—", total: "—" },
    totals: {
      ars: { value: fmt, meta: "MO + flete (ARS)" },
      usd: { value: "USD 0", meta: "Material" },
    },
    datosPdf: {
      plazo: "30 días",
      anticipoPct: "50%",
      saldo: "Contra entrega",
      envio: "—",
      notas: "",
      vigenciaDias: "30",
    },
    lines,
    hasEdits: lines.some((l) => l.edited),
    editsLost: false,
  };
}

const json = (body: unknown) => ({
  status: 200,
  contentType: "application/json",
  body: JSON.stringify(body),
});

async function mockBackend(page: Page) {
  let lines = initial();
  const feedback: unknown[] = [];
  await page.route(`${BASE}/api/quotes/${QID}`, (r: Route) =>
    r.fulfill(
      json({
        id: QID,
        client_name: "C",
        project: "P",
        material: "M",
        status: "draft",
        quote_breakdown: {},
      }),
    ),
  );
  await page.route(`${BASE}/api/quotes/${QID}/calculation`, (r: Route) =>
    r.fulfill(json(response(lines))),
  );
  await page.route(`${BASE}/api/quotes/${QID}/calculation/lines/*`, (r: Route) => {
    const key = decodeURIComponent(r.request().url().split("/lines/")[1]);
    if (r.request().method() === "PATCH") {
      const { action, value } = r.request().postDataJSON();
      lines = lines.map((l) => {
        if (l.key !== key) return l;
        const n = { ...l, edited: true };
        if (action === "delete") n.deleted = true;
        if (action === "set_qty") n.qty = value;
        if (action === "set_price") n.unitPrice = value;
        n.total = n.qty * n.unitPrice;
        return n;
      });
    } else {
      lines =
        key === "all"
          ? initial()
          : lines.map((l) =>
              l.key === key ? mk(l.key, l.label, l.original.qty, l.original.unitPrice) : l,
            );
    }
    return r.fulfill(json(response(lines)));
  });
  await page.route(`${BASE}/api/quotes/${QID}/despiece-feedback`, (r: Route) => {
    feedback.push(r.request().postDataJSON());
    return r.fulfill(json({ ok: true }));
  });
  return feedback;
}

test("cambiar un precio recalcula el total, marca la línea editada y pide el motivo", async ({
  page,
}) => {
  const feedback = await mockBackend(page);
  await page.goto(`/quotes/${QID}/calculo`);
  await page.locator('[data-testid="calc-lines-toggle"]').click();
  await expect(page.locator('[data-testid="grand-total-ars"]')).toContainText("$4.500");

  const price = page.locator('[data-testid="calc-line-price-mo-0"]');
  await price.fill("1500");
  await price.blur();
  await expect(page.locator('[data-testid="grand-total-ars"]')).toContainText("$6.500");
  await expect(page.locator('[data-testid="calc-line-badge-mo-0"]')).toHaveText("editada");
  await expect(page.locator('[data-testid="calc-line-original-mo-0"]')).toContainText("Calculado");

  await page.locator('[data-testid="correction-reason-precio_distinto"]').click();
  await expect.poll(() => feedback.length).toBe(1);
  expect(feedback[0]).toMatchObject({
    action: "calc_edit",
    reason: "precio_distinto",
    piece_id: "mo-0",
  });
});

test("eliminar una línea y deshacerla", async ({ page }) => {
  const feedback = await mockBackend(page);
  await page.goto(`/quotes/${QID}/calculo`);
  await page.locator('[data-testid="calc-lines-toggle"]').click();
  await page.locator('[data-testid="calc-line-delete-mo-1"]').click();
  await expect(page.locator('[data-testid="grand-total-ars"]')).toContainText("$4.000");
  await expect(page.locator('[data-testid="calc-line-mo-1"]')).toHaveAttribute(
    "data-deleted",
    "true",
  );
  await page.locator('[data-testid="correction-reason-no_aplica"]').click();
  await expect.poll(() => feedback.length).toBe(1);
  expect(feedback[0]).toMatchObject({ action: "calc_delete", reason: "no_aplica" });

  await page.locator('[data-testid="calc-line-undo-mo-1"]').click();
  await expect(page.locator('[data-testid="grand-total-ars"]')).toContainText("$4.500");
  await expect(page.locator('[data-testid="calc-line-mo-1"]')).toHaveAttribute(
    "data-edited",
    "false",
  );
});

test("un valor inválido no se guarda", async ({ page }) => {
  await mockBackend(page);
  await page.goto(`/quotes/${QID}/calculo`);
  await page.locator('[data-testid="calc-lines-toggle"]').click();
  const qty = page.locator('[data-testid="calc-line-qty-mo-0"]');
  await qty.fill("abc");
  await qty.blur();
  await expect(page.locator('[data-testid="calc-edited-count"]')).toHaveCount(0);
});
