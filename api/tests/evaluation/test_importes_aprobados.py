"""Importes históricos aprobados (PR 3): los totales y conceptos de presupuestos ya emitidos, contra el calculador.

Esperados = presupuesto emitido (api/examples/*.md), aprobados por el dueño. NO se actualizan cuando cambian los precios:
catálogo, configuración, arquitectos y fecha están congelados por caso. Toda diferencia con el calculador debe estar
documentada como excepción con su derivación hecha a mano; una diferencia sin explicar es DIFIERE y el test FALLA.
"""
import copy

import pytest

from tests.evaluation import aprobados_motor as M

N_ACORDADO = 8  # mínimo acordado con el dueño (9 propuestos; 8 sin el 028)
IDS_APROBADOS = [f"quote-{n}" for n in ("015", "016", "021", "023", "028", "030", "032", "033", "034")]
PERFILES_OBLIGATORIOS = {"sintetico_con_merma", "sintetico_sin_merma", "natural", "pileta_vendida", "anafe", "edificio"}
TODOS = [f"quote-{n:03d}" for n in range(1, 35)]

REFS = M.cargar_aprobados()
POR_ID = {r["id"]: r for r in REFS}


def _clasificar(ref, monkeypatch):
    with M.mundo_congelado(ref, monkeypatch) as (pedidos, desconocidos):
        calc = M.correr(ref)
    assert desconocidos == [], f'{ref["id"]}: pidió catálogos sin congelar: {desconocidos}'
    res = M.clasificar(ref, calc)
    M.REPORTE[ref["id"]] = M.linea_reporte(ref, res)
    return res


# ── la referencia en sí ─────────────────────────────────────────────────────────────────────────────────────

def test_el_conjunto_aprobado_es_el_acordado():
    assert sorted(POR_ID) == IDS_APROBADOS


@pytest.mark.parametrize("ref", REFS, ids=lambda r: r["id"])
def test_la_referencia_dice_quien_la_aprobo_y_de_donde_sale(ref):
    assert ref["aprobado_por"] == "Javi (dueño)" and ref["aprobado_el"] == "2026-12-18"
    assert ref["alcance_aprobacion"] and ref["fuente"]["archivo"].startswith("api/examples/")
    assert all(c.get("cita") for c in ref["complementos_entrada"]), "todo dato agregado al input cita su línea del .md"


@pytest.mark.parametrize("ref", REFS, ids=lambda r: r["id"])
def test_cada_total_de_la_referencia_es_la_suma_de_sus_conceptos(ref):
    """Sin calculador: atrapa un error del propio .md (total que no cierra con sus renglones)."""
    ars, usd = M.suma_de_conceptos(ref)
    assert ref["total_ars"] == pytest.approx(ars, abs=1e-6), f'{ref["id"]}: total ARS {ref["total_ars"]} != suma {ars}'
    assert ref["total_usd"] == usd, f'{ref["id"]}: total USD {ref["total_usd"]} != suma {usd}'


# ── el calculador contra la referencia ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ref", REFS, ids=lambda r: r["id"])
def test_el_calculador_reproduce_el_importe_aprobado(ref, monkeypatch):
    res = _clasificar(ref, monkeypatch)
    assert res["estado"] != M.DIFIERE, M.linea_reporte(ref, res)


# ── cobertura ────────────────────────────────────────────────────────────────────────────────────────────────

def test_hay_al_menos_N_casos_verificados_y_cubren_los_perfiles(monkeypatch):
    ok, difieren = [], []
    for ref in REFS:
        res = _clasificar(ref, monkeypatch)
        if res["estado"] in (M.COINCIDE, M.CON_EXCEPCION):
            ok.append(ref)
        else:
            difieren.append(M.linea_reporte(ref, res))
    assert not difieren, "casos que DIFIEREN (etapa NO cumplida):\n" + "\n".join(difieren)
    assert len(ok) >= N_ACORDADO, f"verificados {len(ok)} < {N_ACORDADO} acordados: etapa NO cumplida"
    perfiles = set().union(*[set(r["perfiles"]) for r in ok])
    assert PERFILES_OBLIGATORIOS <= perfiles, f"perfiles sin cubrir: {PERFILES_OBLIGATORIOS - perfiles}"


def test_verificables_mas_faltantes_mas_excluidos_son_los_34():
    f = M.cargar_faltantes()
    ids = ([r["id"] for r in REFS] + [x["id"] for x in f["faltantes"]] + [x["id"] for x in f["excluidos"]]
           + [x["id"] for x in f["inconsistentes"]])
    assert sorted(ids) == TODOS, "faltan o sobran casos: " + str(set(TODOS) ^ set(ids))
    assert len(ids) == len(set(ids)), "un caso figura en dos listas"
    for x in f["faltantes"] + f["inconsistentes"]:
        assert x["dato_pendiente"], f'{x["id"]}: un faltante sin el dato que falta'


# ── protecciones del propio test ─────────────────────────────────────────────────────────────────────────────

def test_un_precio_no_congelado_hace_fallar_el_caso(monkeypatch):
    ref = copy.deepcopy(POR_ID["quote-034"])
    ref["precios_congelados"]["mano_de_obra"] = [i for i in ref["precios_congelados"]["mano_de_obra"]
                                                 if i["sku"] != "COLOCACION"]
    with M.mundo_congelado(ref, monkeypatch):
        calc = M.correr(ref)
    assert M.clasificar(ref, calc)["estado"] == M.DIFIERE


def test_un_total_distinto_del_aprobado_sin_excepcion_es_DIFIERE(monkeypatch):
    ref = copy.deepcopy(POR_ID["quote-034"])
    ref["total_ars"] += 1
    with M.mundo_congelado(ref, monkeypatch):
        calc = M.correr(ref)
    assert M.clasificar(ref, calc)["estado"] == M.DIFIERE


def test_una_excepcion_con_derivacion_que_no_cierra_es_DIFIERE(monkeypatch):
    ref = copy.deepcopy(POR_ID["quote-016"])
    ref["excepciones"][0]["derivacion_expr"] = "111996"
    with M.mundo_congelado(ref, monkeypatch):
        calc = M.correr(ref)
    assert M.clasificar(ref, calc)["estado"] == M.DIFIERE


def test_una_excepcion_que_ya_no_ocurre_tambien_es_DIFIERE(monkeypatch):
    ref = copy.deepcopy(POR_ID["quote-034"])
    ref["excepciones"] = [{"concepto": "total_ars", "campo": "total", "aprobado": ref["total_ars"],
                           "calculado": ref["total_ars"] + 1, "delta": 1, "causa": "x", "derivacion": "x",
                           "derivacion_expr": str(ref["total_ars"] + 1)}]
    with M.mundo_congelado(ref, monkeypatch):
        calc = M.correr(ref)
    assert M.clasificar(ref, calc)["estado"] == M.DIFIERE


def test_el_resultado_no_depende_del_catalogo_vivo(monkeypatch):
    """Cambiar un precio del catálogo real NO mueve el resultado: está congelado."""
    from app.modules.agent.tools import catalog_tool
    ref = POR_ID["quote-034"]
    with M.mundo_congelado(ref, monkeypatch):
        calc = M.correr(ref)
    assert calc["total_ars"] == ref["total_ars"] and calc["total_usd"] == ref["total_usd"]
    assert catalog_tool._load_catalog.__name__ == "_fake"
