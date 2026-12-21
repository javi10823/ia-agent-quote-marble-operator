"""Caso 4 (bug #3): la obra del pedido. (a) con el chip «Ambiente: cocina» la obra no es «cocina» ni el material;
(b) sin localidad la obra queda vacía con el pendiente de localidad y al cargar la localidad pasa a «{cliente} - {localidad}»;
(c) con «Obra:» explícita se mantiene."""
from tests.golden import flujo as F
from tests.golden.esperados import caso4 as E
from tests.pedido_fixtures import releer


async def _obras(client, db_engine, raiz):
    ped = await F.pedido(client, raiz)
    ids = F.letras(ped)
    obras = {}
    for letra, qid in ids.items():
        q = await releer(db_engine, qid)
        obras[letra] = (q.project, q.localidad)
    return ped, ids, obras


async def test_4a_el_chip_de_ambiente_no_es_la_obra(client, golden, mundo, monkeypatch, db_engine):
    golden("lectura4a")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF_CHIP_AMBIENTE)
    ped, ids, obras = await _obras(client, db_engine, raiz)
    assert obras == {"A": ("Cliente Prueba - Rosario", "Rosario"), "B": ("Cliente Prueba - Rosario", "Rosario")}
    assert ped["datos"]["obra"]["valor"] == "Cliente Prueba - Rosario" and ped["datos"]["pendientes"] == []


async def test_4b_sin_localidad_la_obra_queda_vacia_con_el_pendiente_y_se_completa_al_cargar_la_localidad(client, golden, mundo, monkeypatch, db_engine):
    golden("lectura4b")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF_SIN_LOCALIDAD)
    ped, ids, obras = await _obras(client, db_engine, raiz)
    assert sorted(ids) == ["A", "B"]
    for letra, (obra, localidad) in obras.items():
        assert not obra, f"{letra}: la obra quedó «{obra}» (nunca el material ni el ambiente)"
        assert not localidad
    assert not ped["datos"]["obra"]["valor"]
    assert "localidad" in ped["datos"]["pendientes"], ped["datos"]

    r = await client.patch(f"/api/quotes/{raiz}/pedido", json={"datos": {"localidad": "Funes"}})
    assert r.status_code == 200, r.text
    _ped, _ids, obras = await _obras(client, db_engine, raiz)
    assert obras == {"A": ("Cliente Prueba - Funes", "Funes"), "B": ("Cliente Prueba - Funes", "Funes")}


async def test_4c_la_obra_escrita_por_el_operador_se_mantiene(client, golden, mundo, monkeypatch, db_engine):
    golden("lectura4c")
    F.zona_con_flete(monkeypatch)
    raiz = await F.crear_con_brief(client, E.BRIEF_CON_OBRA)
    ped, ids, obras = await _obras(client, db_engine, raiz)
    assert obras == {"A": ("Casa Prueba", "Rosario"), "B": ("Casa Prueba", "Rosario")}
    assert ped["datos"]["obra"]["valor"] == "Casa Prueba"
