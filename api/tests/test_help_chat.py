"""Chat de ayuda de cada paso: explica, no ejecuta (auditoría del chat de Valentina, 12/12)."""
import json
import types

import pytest

from app.modules.agent import help_chat as hc


@pytest.mark.parametrize("msg", ["dale", "ok", "listo", "seguí", "calculá", "Dale, seguí", "gracias"])
def test_avanzar(msg):
    assert hc.clasificar(msg) == "avanzar"


@pytest.mark.parametrize("msg", ["sacá el zócalo", "cambiá la pileta a Johnson", "agregá una pata a la isla"])
def test_cambio(msg):
    assert hc.clasificar(msg) == "cambio"


@pytest.mark.parametrize("msg", [
    "¿Qué pasa si saco el zócalo?", "¿De dónde sale el m² de material?", "qué es CORTE45",
    "¿Cambio el anticipo a 70/30?", "¿Cuánto sale con Negro Brasil?", "por qué se cobra flete x2",
])
def test_las_preguntas_son_preguntas(msg):
    assert hc.clasificar(msg) == "pregunta"


def test_textos_fijos_dicen_cerrar_y_apretar_el_boton():
    assert "Cerrá este chat" in hc.texto_avanzar("despiece") and "Confirmar y seguir" in hc.texto_avanzar("despiece")
    assert "Generar PDF" in hc.texto_avanzar("pdf")
    assert "calcul" not in hc.texto_avanzar("despiece").lower().replace("para continuar", "")


def test_solo_los_cuatro_pasos_son_ayuda():
    assert all(hc.es_scope_ayuda(s) for s in ("contexto", "despiece", "calculo", "pdf"))
    assert not hc.es_scope_ayuda("flujo") and not hc.es_scope_ayuda(None) and not hc.es_scope_ayuda("")


class _FakeMessages:
    def __init__(self):
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="El CORTE45 es un corte a 45 grados.")])


async def _correr(db_session, mensaje, scope, quote_id="hq1"):
    from app.models.quote import Quote, QuoteStatus
    from app.modules.agent.agent import AgentService
    q = Quote(id=quote_id, client_name="X", project="Y", material="Granito", status=QuoteStatus.DRAFT,
              messages=[{"role": "user", "content": "brief original"}],
              quote_breakdown={"material_name": "Granito", "total_ars": 1000})
    db_session.add(q)
    await db_session.commit()
    svc = AgentService.__new__(AgentService)
    fake = types.SimpleNamespace(messages=_FakeMessages())
    svc.client = fake
    out = []
    async for ch in svc.stream_chat(quote_id, q.messages, mensaje, None, None, db=db_session, scope=scope):
        out.append(ch)
    await db_session.refresh(q)
    return out, fake.messages.calls, q


@pytest.mark.asyncio
async def test_dale_en_un_chat_de_ayuda_no_llama_al_modelo_ni_calcula(db_session):
    out, calls, q = await _correr(db_session, "dale", "despiece")
    assert calls == []
    texto = "".join(c["content"] for c in out if c["type"] == "text")
    assert "Cerrá este chat" in texto and "Calculando" not in texto
    assert out[-1]["type"] == "done"
    assert q.messages == [{"role": "user", "content": "brief original"}]


@pytest.mark.asyncio
async def test_la_pregunta_va_sin_herramientas_y_no_guarda_nada(db_session):
    out, calls, q = await _correr(db_session, "¿Qué es CORTE45?", "calculo")
    assert len(calls) == 1 and "tools" not in calls[0]
    assert any(c["type"] == "text" and "CORTE45" in c["content"] for c in out)
    assert q.messages == [{"role": "user", "content": "brief original"}]
    assert q.quote_breakdown == {"material_name": "Granito", "total_ars": 1000}


@pytest.mark.asyncio
async def test_pedir_un_cambio_no_toca_el_presupuesto(db_session):
    out, calls, q = await _correr(db_session, "sacá el zócalo", "calculo")
    assert calls == []
    assert q.quote_breakdown == {"material_name": "Granito", "total_ars": 1000}


@pytest.mark.asyncio
async def test_un_corte_del_modelo_llega_como_error_visible(db_session):
    from app.models.quote import Quote, QuoteStatus
    from app.modules.agent.agent import AgentService
    db_session.add(Quote(id="hq9", client_name="X", project="Y", status=QuoteStatus.DRAFT, messages=[]))
    await db_session.commit()
    svc = AgentService.__new__(AgentService)

    class _Boom:
        async def create(self, **kw):
            raise RuntimeError("529")
    svc.client = types.SimpleNamespace(messages=_Boom())
    out = [c async for c in svc.stream_chat("hq9", [], "¿qué es CORTE45?", None, None, db=db_session, scope="pdf")]
    assert out[0]["type"] == "error" and out[0]["content"]
    assert out[-1]["type"] == "done" and out[-1].get("error") is True


@pytest.mark.asyncio
async def test_el_endpoint_acepta_scope_y_responde_sin_llamar_al_modelo(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    db_session.add(Quote(id="hq2", client_name="X", project="Y", status=QuoteStatus.DRAFT, messages=[]))
    await db_session.commit()
    r = await client.post("/api/quotes/hq2/chat", data={"message": "dale", "scope": "despiece"})
    assert r.status_code == 200
    chunks = [json.loads(l[6:]) for l in r.text.split("\n") if l.startswith("data: ")]
    assert any("Cerrá este chat" in c.get("content", "") for c in chunks)


def test_las_preguntas_no_activan_el_editor_de_tarjeta():
    from app.modules.agent.question_guard import is_pure_question
    for s in ("¿Qué pasa si saco el zócalo?", "¿Falta algún zócalo en la isla?"):
        assert is_pure_question(s)


# ── El chat no dice «Listo» a un pedido de cambio (visto en producción, 29/12) ──

@pytest.mark.parametrize("msg", [
    "dale, poné pileta empotrada", "bueno sacá el flete", "ok, cambiá el material a dekton",
    "dale sacá la colocación", "perfecto pero falta el anafe", "sacale la colocación",
    "sacame el anafe", "ponele anafe y zócalo de 5", "agregale un zócalo lateral de 60",
    "quiero que saques el flete", "sin colocación", "el cliente no quiere colocación",
    "el plazo ponelo en 45 días", "sí, sacalo", "[PIEZA_CHAT:p1] dale, corregí el largo a 2,10",
])
def test_un_pedido_de_cambio_nunca_es_avanzar(msg):
    assert hc.clasificar(msg) == "cambio"


@pytest.mark.parametrize("msg", [
    "si le saco la pileta", "si saco el zocalo cuanto baja", "gracias, y el plazo",
    "bueno, explicame el total", "sumame cuánto da el material",
])
def test_una_consulta_que_arranca_con_relleno_no_es_avanzar(msg):
    assert hc.clasificar(msg) != "avanzar"


@pytest.mark.parametrize("msg", [
    "sí", "dale!", "ok, seguí", "Dale, confirmá y seguí", "listo, gracias", "perfecto, muchas gracias",
    "está bien", "[PIEZA_CHAT:p1] dale",
])
def test_solo_palabras_de_avance_es_avanzar(msg):
    assert hc.clasificar(msg) == "avanzar"


@pytest.mark.parametrize("scope,boton", [
    ("contexto", "«Confirmar y pasar a despiece →»"),
    ("despiece", "«Confirmar y seguir →»"),
    ("calculo", "«Confirmar y generar PDF →»"),
    ("pdf", "«Generar PDF"),
])
def test_los_textos_nombran_el_boton_de_la_pantalla(scope, boton):
    assert boton in hc.texto_avanzar(scope)
    assert "listo" not in hc.texto_avanzar(scope).lower()
    assert "no cambié nada" in hc.texto_cambio(scope).lower()


def test_el_cambio_en_calculo_dice_donde_se_hace():
    texto = hc.texto_cambio("calculo")
    for control in ("«Opciones del presupuesto»", "«Editar líneas»", "«Recotizar con otro material»"):
        assert control in texto


def _quote(**bd):
    return types.SimpleNamespace(client_name="X", project="Y", material="Silestone", localidad="Rosario",
                                 pileta=None, anafe=None, quote_breakdown=bd)


def test_el_contexto_explica_la_colocacion_por_m2_y_la_merma():
    ctx = hc.build_help_context("calculo", _quote(
        material_m2=1.3, delivery_days="30 dias",
        merma={"aplica": False, "motivo": "Desperdicio 0.8 m² < 1.0 → sin sobrante"},
        mo_items=[{"description": "Colocación", "quantity": 1.3, "unit_price": 60135, "total": 78176}],
    ))
    assert "Colocación: 1,30 m² × $60.135 = $78.176" in ctx
    assert "se cobra por m²" in ctx
    assert "MERMA: no aplica — Desperdicio 0.8 m² < 1.0 → sin sobrante" in ctx
    assert "PLAZO DE ENTREGA: 30 dias" in ctx


def test_en_contexto_avisa_que_el_pedido_no_es_lo_cargado():
    ctx = hc.build_help_context("contexto", _quote(), "Mesada con anafe")
    assert "no quiere decir que ya esté cargado" in ctx


def test_el_sistema_prohibe_inventar_y_decir_que_hizo_algo():
    s = hc.SYSTEM.lower()
    assert "no tengo ese dato" in s and "vigencia" in s and "«listo»" in s


@pytest.mark.parametrize("msg", ["no está bien", "listo no", "todo bien no", "no", "no sigas"])
def test_una_negativa_no_es_avanzar(msg):
    assert hc.clasificar(msg) != "avanzar"


def test_el_total_lleva_material_piletas_y_descuentos():
    ctx = hc.build_help_context("calculo", _quote(
        material_price_unit=519, material_total=639, material_total_bruto=675, material_currency="USD", material_m2=1.3,
        sobrante_total=120, discount_pct=5, discount_amount=36, mo_discount_amount=1000,
        sinks=[{"name": "Johnson E50", "quantity": 1, "unit_price": 90000}], total_ars=1, total_usd=2,
    ))
    assert "MATERIAL COTIZADO: 1,30 m² × USD 519 = USD 675" in ctx
    assert "SOBRANTE: USD 120" in ctx
    assert "DESCUENTO SOBRE MATERIAL: 5% = USD 36" in ctx
    assert "DESCUENTO SOBRE MANO DE OBRA: $1.000" in ctx
    assert "PILETAS QUE SE VENDEN: Johnson E50: 1 × $90.000" in ctx


def test_el_despiece_lleva_las_piezas_y_su_suma():
    tramo = {"descripcion": "Mesada de cocina", "largo_m": {"valor": 2.0}, "ancho_m": {"valor": 0.6},
             "zocalos": [{"lado": "trasero", "ml": 2.0, "alto_m": 0.05}]}
    ctx = hc.build_help_context("despiece", _quote(dual_read_result={"sectores": [{"tramos": [tramo]}]}))
    assert "Mesada de cocina 2,00 × 0,60 m" in ctx and "Zócalo trasero 2,00 × 0,05 m" in ctx
    assert "SUMA DE LAS PIEZAS: 1,30 m²" in ctx


def test_anafe_sin_marcar_no_se_afirma_que_no_lleva():
    q = _quote()
    q.anafe = False  # es el valor por defecto de la columna: no quiere decir que lo hayan contestado
    assert "ANAFE" not in hc.build_help_context("contexto", q)
    q.anafe = True
    assert "ANAFE: sí" in hc.build_help_context("contexto", q)


@pytest.mark.asyncio
async def test_el_chat_recibe_el_pedido_original(db_session):
    _, calls, _ = await _correr(db_session, "¿qué decía el pedido?", "contexto")
    assert "brief original" in calls[0]["messages"][0]["content"]


def test_la_cuenta_del_material_cierra_con_descuento():
    ctx = hc.build_help_context("calculo", _quote(
        material_price_unit=200, material_total=1140, material_total_bruto=1200, material_currency="USD",
        material_m2=6, discount_pct=5, discount_amount=60,
    ))
    assert "MATERIAL COTIZADO: 6,00 m² × USD 200 = USD 1.200" in ctx
    assert "MATERIAL CON EL DESCUENTO: USD 1.140" in ctx


def test_en_solo_piletas_el_descuento_es_sobre_las_piletas():
    ctx = hc.build_help_context("calculo", _quote(material_total=0, discount_pct=5, discount_amount=4500))
    assert "DESCUENTO SOBRE PILETAS: 5% = $4.500" in ctx
