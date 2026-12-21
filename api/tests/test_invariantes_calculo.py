"""Invariantes del cálculo con entradas al azar (random.Random con semilla fija; sin hypothesis).

Se corre `calculate_quote` de verdad sobre el mundo congelado (sin modelo ni red). La aritmética esperada está escrita acá
con Decimal, independiente de la app. Piezas de 0,3–3,5 m × 0,4–1,2 m, cantidades 1–12.
I1 el orden de las piezas no cambia nada · I2 m² = suma exacta, redondeo solo al final, mitad hacia arriba ·
I3 calcular dos veces da lo mismo y la entrada no se toca · I4 N piletas = N pegados y el flete no cambia ·
I5 Negro Brasil y los naturales nunca tienen sobrante · I6 la pantalla del cálculo suma lo que dice el total."""
import copy
import random
import uuid
from decimal import ROUND_HALF_UP, Decimal

import pytest

from app.models.quote import Quote, QuoteStatus
from tests.calculo_congelado import calcular, entrada_base, mundo_congelado  # noqa: F401

SEMILLA = 20261221
ITERACIONES = 200
MATERIALES = [("SILESTONE BLANCO NORTE", True), ("GRANITO NEGRO BRASIL EXTRA", False), ("GRANITO GRIS MARA EXTRA 2 ESP", False)]


def _cm(rng, lo, hi) -> float:
    return rng.randint(int(lo * 100), int(hi * 100)) / 100


def _entrada(rng) -> dict:
    material = rng.choice(MATERIALES)[0]
    piezas = [{"description": f"Mesada {i}", "largo": _cm(rng, 0.3, 3.5), "prof": _cm(rng, 0.4, 1.2),
               **({"quantity": rng.randint(2, 12)} if rng.random() < 0.3 else {})}
              for i in range(1, rng.randint(1, 5) + 1)]
    return entrada_base(material=material, pieces=piezas, pileta_qty=rng.randint(1, 3), anafe=rng.random() < 0.5)


def _entradas(n=ITERACIONES):
    rng = random.Random(SEMILLA)
    return [_entrada(rng) for _ in range(n)]


def _m2_esperado(entrada: dict) -> Decimal:
    exacto = sum(Decimal(str(p["largo"])) * Decimal(str(p["prof"])) * p.get("quantity", 1) for p in entrada["pieces"])
    return exacto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _lineas_mo(r: dict) -> list[tuple]:
    return sorted((m["description"], m["quantity"], m["unit_price"], m["total"]) for m in r["mo_items"])


def test_i1_el_orden_de_las_piezas_no_cambia_totales_ni_lineas(mundo_congelado):
    rng = random.Random(SEMILLA + 1)
    for e in _entradas():
        base = calcular(e)
        barajada = copy.deepcopy(e)
        rng.shuffle(barajada["pieces"])
        r = calcular(barajada)
        for k in ("material_m2", "material_total", "total_ars", "total_usd", "sobrante_m2", "sobrante_total"):
            assert r[k] == base[k], (k, e["pieces"])
        assert _lineas_mo(r) == _lineas_mo(base), e["pieces"]


def test_i2_el_m2_es_la_suma_exacta_redondeada_solo_al_final(mundo_congelado):
    for e in _entradas():
        r = calcular(e)
        assert Decimal(str(r["material_m2"])) == _m2_esperado(e), e["pieces"]


def test_i2_el_redondeo_es_mitad_hacia_arriba_no_al_par(mundo_congelado):
    # 1,25 × 0,50 = 0,625 → 0,63 (el redondeo al par de Python daría 0,62)
    r = calcular(entrada_base(pieces=[{"description": "Mesada", "largo": 1.25, "prof": 0.5}]))
    assert r["material_m2"] == 0.63


def test_i3_calcular_dos_veces_da_lo_mismo_y_no_toca_la_entrada(mundo_congelado):
    from app.modules.quote_engine.calculator import calculate_quote

    for e in _entradas():
        antes = copy.deepcopy(e)
        r1 = calculate_quote(e)
        assert e == antes, "calculate_quote modificó su entrada"
        r2 = calculate_quote(e)
        assert r1 == r2 and e == antes


def test_i4_con_n_piletas_el_pegado_cuesta_n_veces_y_el_flete_no_cambia(mundo_congelado):
    rng = random.Random(SEMILLA + 4)
    for _ in range(ITERACIONES):
        e = _entrada(rng)
        e["pileta"], n = "empotrada_cliente", rng.randint(1, 6)
        uno = calcular({**e, "pileta_qty": 1})
        varias = calcular({**e, "pileta_qty": n})
        pegado = lambda r: next(m for m in r["mo_items"] if "pegado" in m["description"].lower())  # noqa: E731
        flete = lambda r: next(m for m in r["mo_items"] if "flete" in m["description"].lower())  # noqa: E731
        assert pegado(varias)["quantity"] == n
        assert pegado(varias)["total"] == n * pegado(uno)["unit_price"] == n * pegado(varias)["unit_price"]
        assert flete(varias) == flete(uno)


def test_i5_negro_brasil_y_los_naturales_nunca_tienen_sobrante(mundo_congelado):
    naturales = {m for m, sintetico in MATERIALES if not sintetico}
    vistos = 0
    for e in _entradas():
        if e["material"] not in naturales:
            continue
        vistos += 1
        r = calcular(e)
        assert r["sobrante_m2"] == 0 and r["sobrante_total"] == 0 and not r["merma"]["aplica"], (e["material"], e["pieces"])
        assert not any("sobrante" in m["description"].lower() for m in r["mo_items"])
    assert vistos > 50                         # el sorteo sí probó naturales


async def test_i6_la_pantalla_suma_en_cada_moneda_lo_que_dice_el_total(client, db_session, mundo_congelado):
    rng = random.Random(SEMILLA + 6)
    hubo_descuento = False
    for i in range(40):
        e = _entrada(rng)
        r = calcular(e)
        qid = str(uuid.uuid4())
        db_session.add(Quote(id=qid, client_name="Cliente Prueba", project="P", material=e["material"], status=QuoteStatus.DRAFT,
                             total_ars=r["total_ars"], total_usd=r["total_usd"], quote_breakdown=r))
        await db_session.commit()
        resp = await client.get(f"/api/quotes/{qid}/calculation")
        assert resp.status_code == 200, resp.text
        vivas = [x for x in resp.json()["lines"] if not x["deleted"]]
        ars = sum(x["total"] for x in vivas if x["currency"] == "ARS")
        usd = sum(x["total"] for x in vivas if x["currency"] == "USD")
        # los descuentos (5 % del material desde cierto m², % sobre mano de obra) no son una línea editable: la pantalla
        # los muestra como renglón aparte y restan del total
        desc_material = r.get("discount_amount", 0)             # en la moneda del material
        en_pesos = r["material_currency"] == "ARS"
        esperado = (ars - r.get("mo_discount_amount", 0) - (desc_material if en_pesos else 0), usd - (0 if en_pesos else desc_material))
        assert esperado == (r["total_ars"], r["total_usd"]), (i, e["material"], e["pieces"])
        hubo_descuento = hubo_descuento or bool(r.get("discount_amount"))
    assert hubo_descuento                       # el sorteo sí probó un presupuesto con descuento
