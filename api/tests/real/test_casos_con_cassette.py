"""Las MISMAS aserciones del runner real (casos.py), corridas con el modelo doblado por los cassettes de tests/golden y la
red cerrada. Con el cassette bueno pasan; con un cassette ROTO a propósito (en memoria, sin tocar cassette.py) tienen que
fallar: eso prueba que las aserciones del runner real miran lo que dicen mirar. Cero gasto."""
from __future__ import annotations

import json

import pytest

from tests.golden import cassette as C
from tests.golden.entorno import bloquear_red, congelar_mundo
from tests.real import casos as K


class CassetteRoto(C.Cassette):
    """Cassette que cambia la respuesta del modelo en memoria (reemplazos de texto sobre su JSON)."""
    CAMBIOS: list[tuple[str, str]] = []

    def consumir(self, clave):
        r = super().consumir(clave)
        txt = json.dumps(r, ensure_ascii=False)
        for a, b in self.CAMBIOS:
            txt = txt.replace(a, b)
        return json.loads(txt)


def roto(*cambios):
    return type("Roto", (CassetteRoto,), {"CAMBIOS": list(cambios)})


MUTANTES = {
    "cantidad_12_a_1": ("C5", [('\\"quantity\\": 12', '\\"quantity\\": 1'), ('"quantity": 12', '"quantity": 1'),
                               ('\\"anafe_count\\": 12', '\\"anafe_count\\": 1'), ('\\"pileta_count\\": 12', '\\"pileta_count\\": 1')]),
    "bano_en_silestone": ("C1", [('Granito Negro Brasil\\", \\"lineas\\": [3]', 'Silestone Blanco Norte\\", \\"lineas\\": [3]')]),
    "localidad_borrada": ("C1", [('\\"localidad\\": \\"Rosario\\"', '\\"localidad\\": null')]),
    "vanitory_de_0_60": ("C1", [('\\"largo\\": 1.2, \\"prof\\": 0.5', '\\"largo\\": 0.6, \\"prof\\": 0.5')]),
}


async def _correr(ids: list[str], client, db_engine, monkeypatch, clase=C.Cassette, estricto=True):
    r = C.Registro()
    from app.core import auth

    auth._chat_limiter._hits.clear()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    bloquear_red(monkeypatch, r.anotar)
    C.instalar(monkeypatch, None, r)
    pedidos, desconocidos = congelar_mundo(monkeypatch)
    casos = [K.POR_ID[i] for i in ids]
    nombres = []
    for c in casos:
        nombres += [n for n in c.cassettes if n not in nombres]
    C.instalar(monkeypatch, clase(r, nombres), r)
    ctx = K.Ctx(client, db_engine, monkeypatch, "cassette")
    por_caso = {}
    for c in casos:
        por_caso[c.id] = await K.ejecutar(c, ctx)
    if estricto:
        assert r.pendientes() == [] and desconocidos == []
    return por_caso


@pytest.mark.parametrize("ids", [["C1", "C7"], ["C2"], ["C3"], ["C4"], ["C5"]], ids=lambda x: "+".join(x))
async def test_con_el_cassette_bueno_pasan_todas_las_aserciones(ids, client, db_engine, monkeypatch):
    por_caso = await _correr(ids, client, db_engine, monkeypatch)
    for cid, chequeos in por_caso.items():
        assert chequeos, cid
        malos = [(c.id, c.esperado, c.observado) for c in chequeos if not c.ok]
        assert malos == [], (cid, malos)


@pytest.mark.parametrize("nombre", list(MUTANTES))
async def test_con_un_cassette_roto_alguna_asercion_critica_falla(nombre, client, db_engine, monkeypatch):
    caso, cambios = MUTANTES[nombre]
    por_caso = await _correr([caso], client, db_engine, monkeypatch, clase=roto(*cambios), estricto=False)
    fallas = [c.id for c in por_caso[caso] if c.critico and not c.ok]
    assert fallas, f"el cassette roto «{nombre}» no hizo fallar ninguna aserción crítica de {caso}"


def test_los_casos_sin_cassette_estan_declarados():
    assert [c.id for c in K.CASOS if c.cassettes is None] == ["C6", "B1", "B2", "B3"]


def test_firma_de_las_metamorficas_ignora_letras_y_orden():
    from tests.real.casos_meta import firma

    def ped(letra_a, letra_b, orden):
        a = {"clave": "cocina", "piezas": [{"largo_m": 2.6, "ancho_m": 0.6}, {"largo_m": 2.0, "ancho_m": 1.0}][::orden],
             "presupuestos": [{"letra": letra_a, "material": "Silestone"}]}
        b = {"clave": "bano", "piezas": [{"largo_m": 1.2, "ancho_m": 0.5}], "presupuestos": [{"letra": letra_b, "material": "Granito"}]}
        return {"ambientes": [a, b][::orden]}

    assert firma(ped("A", "B", 1)) == firma(ped("B", "A", -1))
    mal = ped("A", "B", 1)
    mal["ambientes"][1]["presupuestos"][0]["material"] = "Silestone"
    assert firma(mal) != firma(ped("A", "B", 1))
