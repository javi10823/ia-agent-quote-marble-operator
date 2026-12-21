"""300 desgloses mutados contra `validate_despiece` (random.Random con semilla fija, sin hypothesis).

Q1: el validador nunca lanza. Q2: un dato inválido (NaN, infinito, negativo, texto donde va un número, una pieza o fila que no
es un dict) ⇒ ok falso (decisión del dueño: bloquea la emisión). Q3: `/generate` con ese desglose responde 422 y no crea archivos.
Los desgloses válidos de partida salen del calculador real con el mundo congelado."""
import copy
import math
import random
import uuid

import pytest

from app.models.quote import Quote, QuoteStatus
from app.modules.agent.tools.validation_tool import validate_despiece
from tests.calculo_congelado import calcular, entrada_base, mundo_congelado  # noqa: F401

SEMILLA = 20261221
N = 300
CAMPOS_TOP = ["material_m2", "material_total", "material_price_unit", "total_ars", "total_usd", "total_mo_ars", "sobrante_m2"]
INVALIDOS = [("nan", float("nan")), ("inf", math.inf), ("menos_inf", -math.inf), ("negativo", -7.5), ("negativo_entero", -1),
             ("texto", "abc"), ("texto_numerico", "12,5"), ("lista", [1])]
BASES = [entrada_base(),
         entrada_base(material="GRANITO NEGRO BRASIL EXTRA", pileta="apoyo", anafe=False),
         entrada_base(pieces=[{"description": "Mesada", "largo": 1.8, "prof": 0.62}, {"description": "Isla", "largo": 2.0, "prof": 1.0}],
                      pileta_qty=2)]


def _mutar(rng: random.Random, bd: dict) -> tuple[dict, str, bool]:
    """(desglose mutado, descripción, debe_ser_invalido)."""
    tipo = rng.choice(["top", "mo", "pieza", "fila_no_dict", "pieza_duplicada", "cero", "estructura", "ausente"])
    if tipo == "top":
        campo = rng.choice(CAMPOS_TOP)
        nombre, valor = rng.choice(INVALIDOS)
        bd[campo] = valor
        return bd, f"top:{campo}={nombre}", True
    if tipo == "mo":
        i = rng.randrange(len(bd["mo_items"]))
        campo = rng.choice(["quantity", "unit_price", "total"])
        nombre, valor = rng.choice(INVALIDOS)
        bd["mo_items"][i][campo] = valor
        return bd, f"mo[{i}].{campo}={nombre}", True
    if tipo == "pieza":
        i = rng.randrange(len(bd["piece_details"]))
        campo = rng.choice(["largo", "dim2", "m2", "quantity"])
        nombre, valor = rng.choice(INVALIDOS)
        bd["piece_details"][i][campo] = valor
        return bd, f"pieza[{i}].{campo}={nombre}", True
    if tipo == "fila_no_dict":
        lista = rng.choice(["piece_details", "mo_items"])
        i = rng.randrange(len(bd[lista]))
        bd[lista][i] = rng.choice(["Mesada 2,6 x 0,6", 5, None, [1, 2], 3.5])
        return bd, f"{lista}[{i}]=no_dict", True
    if tipo == "pieza_duplicada":
        bd["piece_details"].append(copy.deepcopy(bd["piece_details"][0]))   # hoy ya da error: m² ≠ suma de piezas
        return bd, "pieza_duplicada", True
    if tipo == "cero":
        campo = rng.choice(["material_m2", "material_price_unit"])
        bd[campo] = 0
        return bd, f"cero:{campo}", True
    if tipo == "estructura":
        # un campo con la forma equivocada: los chequeos que lo leen se rompen (no se pueden tragar como advertencia)
        campo, valor = rng.choice([("merma", "sin merma"), ("merma", [1]), ("material_name", 5), ("material_type", 7),
                                   ("sectors", "Cocina"), ("dual_read_result", "x")])
        if campo in ("merma", "material_name", "material_type"):
            bd[campo] = valor
            return bd, f"estructura:{campo}", True
        bd[campo] = valor
        return bd, f"estructura:{campo}", False        # estos campos los lee otro código, no el validador: solo Q1
    # ausente: sacar un campo (no es inválido por sí solo: solo Q1)
    bd.pop(rng.choice(CAMPOS_TOP + ["mo_items", "piece_details", "merma"]), None)
    return bd, "ausente", False


def _desgloses():
    rng = random.Random(SEMILLA)
    base = [calcular(b) for b in BASES]
    assert all(validate_despiece(copy.deepcopy(b)).ok for b in base), "los desgloses de partida deben ser válidos"
    for _ in range(N):
        bd, desc, invalido = _mutar(rng, copy.deepcopy(rng.choice(base)))
        yield bd, desc, invalido


def test_q1_q2_el_validador_nunca_lanza_y_un_dato_invalido_bloquea(mundo_congelado):
    fallas, sin_error = [], []
    for bd, desc, invalido in _desgloses():
        try:
            r = validate_despiece(copy.deepcopy(bd))
        except Exception as e:  # noqa: BLE001
            fallas.append(f"{desc}: lanzó {type(e).__name__}: {e}")
            continue
        if invalido and r.ok:
            sin_error.append(desc)
    assert not fallas, fallas[:10]
    assert not sin_error, f"{len(sin_error)} desgloses inválidos pasaron como ok: {sorted(set(sin_error))[:15]}"


def test_el_desglose_valido_sigue_valido_y_sin_errores_de_datos(mundo_congelado):
    for b in BASES:
        r = validate_despiece(calcular(b))
        assert r.ok and not r.errors


@pytest.mark.parametrize("campo,valor", [("total_ars", float("nan")), ("material_m2", "abc"), ("material_total", -5)])
async def test_q3_generate_con_un_desglose_invalido_da_422_y_no_crea_archivos(
        client, db_session, monkeypatch, tmp_path, mundo_congelado, campo, valor):
    from app.modules.agent.tools import document_tool

    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(document_tool, "OUTPUT_DIR", tmp_path)
    bd = calcular(entrada_base())
    bd[campo] = valor
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="Cliente Prueba", project="P", material="SILESTONE BLANCO NORTE",
                         status=QuoteStatus.DRAFT, quote_breakdown=bd))
    await db_session.commit()
    for via in ("generate", "validate", "regenerate"):
        r = await client.post(f"/api/quotes/{qid}/{via}")
        assert r.status_code == 422, f"{via}: {r.status_code} {r.text[:200]}"
    assert list(tmp_path.iterdir()) == []
