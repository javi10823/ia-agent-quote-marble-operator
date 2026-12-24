"""Cliente, obra y material escritos en el plano. Textos y esperados a mano."""
from types import SimpleNamespace

import pytest

from app.modules.quote_engine.precarga_rotulo import aplicar_rotulo, leer_rotulo

PLANO = ("COCINA - Mesada en L - Granito Gris Mara\nCliente: PRUEBA | Obra: Casa demo | Cotas en metros\n2.40\n"
         "Zocalo: 5 cm en el fondo y laterales contra pared. Pileta de apoyo.")
TODO = {"client_name": "PRUEBA", "project": "Casa demo", "material": "GRANITO GRIS MARA EXTRA 2 ESP"}


def _q(**k):
    return SimpleNamespace(**{"client_name": "", "project": "", "material": None, **k})


def test_lee_el_rotulo():
    assert leer_rotulo([PLANO]) == TODO
    assert leer_rotulo(["Material: Silestone Blanco Norte"]) == {"material": "SILESTONE BLANCO NORTE"}
    assert leer_rotulo(["Granito Gris Mara Leather"]) == {"material": "GRANITO GRIS MARA LEATHER"}


@pytest.mark.parametrize("texto", [
    "Opcion 1: Granito Gris Mara\nOpcion 2: Silestone Blanco Norte", "Granito Gris Mara o Silestone Blanco Norte",
    "Granito Gris Mara\nSilestone Blanco Norte", "Zocalo de granito gris mara", "Revestimiento - Neolith Calacatta",
    "Granito a definir", "Granito", "No usar granito gris mara", "Granito Gris Mara\nMarmol Carrara",
    "COTIZAR EN:\nGranito Gris Mara\nBlanco Paloma", "Granito Gris Mara - Blanco Norte",
    "COCINA - Granito Gris Mara\nBAÑO - Carrara", "Granito Gris Mara 3 cm", "Silestone Miami White",
    "Umbral - Granito Gris Mara", "Material: Granito Gris Mara\nIsla: Negro Brasil",
    "Material: Granito Gris Mara\nBAÑO: CARRARA", "Material: Mármol blanco",
])
def test_ante_la_duda_no_elige_material(texto):
    assert "material" not in leer_rotulo([texto])


def test_completa_solo_lo_que_nadie_dijo_y_el_operador_manda():
    bd, cols = {}, {"client_name": "Juan"}
    aplicar_rotulo(bd, cols, _q(), leer_rotulo([PLANO]), ["en silestone"])
    assert cols == {"client_name": "Juan", "project": "Casa demo"}
    assert bd == {"datos_origen": {"project": "Casa demo"}, "project_source": "plano"}
    bd, cols = {}, {}
    aplicar_rotulo(bd, cols, _q(material="DEKTON AURA 8MM", client_name="Ana"), leer_rotulo([PLANO]), [])
    assert cols == {"project": "Casa demo"}


def test_un_plano_nuevo_reemplaza_solo_lo_que_vino_del_anterior():
    q = _q(client_name="PRUEBA", project="Otra obra", material="GRANITO GRIS MARA EXTRA 2 ESP")
    bd, cols = {"datos_origen": dict(TODO)}, {}
    aplicar_rotulo(bd, cols, q, {}, [])
    assert cols == {"client_name": "", "material": None} and "datos_origen" not in bd


@pytest.mark.asyncio
@pytest.mark.parametrize("dicho, material", [("presupuesto", "GRANITO GRIS MARA EXTRA 2 ESP"), ("cotizar en negro brasil", None)])
async def test_el_camino_del_plano_guarda_y_la_pantalla_lo_marca(db_session, monkeypatch, dicho, material):
    from sqlalchemy import select

    from app.models.quote import Quote, QuoteStatus
    from app.modules.agent import agent as agent_mod
    from app.modules.quote_engine import context_analyzer, dual_reader
    from app.modules.quote_engine.pedido import armar_pedido

    async def _lectura(*a, **k):
        return {"sectores": [{"id": "s0", "tipo": "cocina", "tramos": [{"id": "t0", "descripcion": "Mesada", "largo_m": {"valor": 2.4}, "zocalos": []}]}]}

    async def _contexto(*a, **k):
        return {"assumptions": [], "pending_questions": []}

    monkeypatch.setattr(dual_reader, "dual_read_crop", _lectura)
    monkeypatch.setattr(context_analyzer, "build_context_analysis", _contexto)
    db_session.add(Quote(id="q-rotulo", client_name="", project="", status=QuoteStatus.DRAFT, quote_breakdown={}))
    await db_session.commit()
    ok, _ = await agent_mod._run_dual_read(db_session, "q-rotulo", b"plano", user_message=dicho, plan_hash="h",
                                          extracted_cota_values=[2.4], plan_texto=PLANO)
    assert ok
    q = (await db_session.execute(select(Quote).where(Quote.id == "q-rotulo"))).scalar_one()
    await db_session.refresh(q)
    assert (q.client_name, q.project) == ("PRUEBA", "Casa demo")
    if not material:
        assert q.material != "GRANITO GRIS MARA EXTRA 2 ESP"
        return
    assert q.material == material
    ped = armar_pedido([q], q.id)
    assert ped["datos"]["cliente_del_plano"] and ped["datos"]["obra"] == {"valor": "Casa demo", "origen": "plano"}
    assert ped["ambientes"][0]["presupuestos"][0]["nota"] == "Leído del plano"


def test_celdas_unidas_y_a_definir_no_se_cargan():
    assert leer_rotulo(["Cliente: Juan Perez Obra: Casa Funes Escala: 1:50"]) == {}
    assert leer_rotulo(["Cliente: a definir"]) == {}
    assert leer_rotulo(["Obra: Pasco 1200 - Depto 3B"]) == {"project": "Pasco 1200 - Depto 3B"}


def test_plano_nuevo_cede_ante_lo_que_dice_el_pedido():
    q = _q(client_name="PRUEBA", project="Casa demo", material="GRANITO GRIS MARA EXTRA 2 ESP")
    bd, cols = {"datos_origen": dict(TODO)}, {}
    aplicar_rotulo(bd, cols, q, leer_rotulo([PLANO]), ["en silestone blanco norte, cliente Ana"],
                   {"client_name": "Ana", "material": "Silestone Blanco Norte"})
    assert cols == {"client_name": "Ana", "project": "Casa demo", "material": "Silestone Blanco Norte"}
    assert bd["datos_origen"] == {"project": "Casa demo"}


@pytest.mark.parametrize("texto", [
    "Cliente: ________", "Obra: -", "Cliente: Ana Ruiz PLANTA COCINA", "Cliente: Ana Ruiz Fecha 12/03/2026",
])
def test_rotulo_vacio_o_pegado_no_se_carga(texto):
    assert leer_rotulo([texto]) == {}


def test_el_cliente_que_escribio_el_operador_gana_al_del_plano():
    cols: dict = {}
    bd: dict = {}
    aplicar_rotulo(bd, cols, _q(), leer_rotulo([PLANO]),
                   ["Cliente: PRUEBA LOCAL · Plazo: 30 días\n\nProcesá este brief y armá presupuesto."])
    assert cols["client_name"] == "PRUEBA LOCAL"
    assert "client_name" not in bd["datos_origen"]  # no salió del plano


def test_hablar_del_cliente_no_es_nombrarlo():
    cols: dict = {}
    aplicar_rotulo({}, cols, _q(), leer_rotulo([PLANO]), ["el cliente trae la pileta"])
    assert cols["client_name"] == "PRUEBA"
