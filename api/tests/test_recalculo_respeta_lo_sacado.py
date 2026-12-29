"""Lo que el operador sacó del presupuesto no vuelve solo al recalcular, y vuelve si lo pide."""
import copy

import pytest

from app.modules.quote_engine.mo_quitados import pedidos_de_nuevo
from tests.test_derive_reproduce import FALDON, _derivar
from tests.test_opciones_quitadas import TODO, _chat, _descs, _original

ENTRADA = dict(TODO, pileta="empotrada_cliente", pileta_qty=1, tomas_qty=2,
               pieces=[*TODO["pieces"], {"description": "Alzada", "largo": 2.0, "alto": 0.6}])
# El modelo repite todo lo de antes, aunque el mensaje hable de otra cosa.
REPITE = dict(ENTRADA, skip_flete=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("palabras", [
    ["pulido"], ["buña"], ["corte 45"], ["armado frentín", "corte", "buña"], ["colocación"], ["anafe"],
    ["flete"], ["pileta"], ["toma"],
])
async def test_lo_sacado_no_vuelve_aunque_el_modelo_lo_repita(client, palabras):
    _, qid = await _original(client, ENTRADA)
    sacado = await _chat(qid, "patch_quote_mo", {"remove_items": palabras}, "sacalo")
    for mensaje in ("cambiá el plazo", "ahora revisalo de nuevo"):  # sigue afuera en más de un recálculo
        nuevo = await _chat(qid, "calculate_quote", copy.deepcopy(REPITE), mensaje)
        assert _descs(nuevo) == _descs(sacado)
        assert (nuevo["total_ars"], nuevo["total_usd"]) == (sacado["total_ars"], sacado["total_usd"])
    assert any("lo sacaste antes" in w for w in nuevo["warnings"])


@pytest.mark.asyncio
async def test_sacar_la_toma_no_se_lleva_el_flete(client):
    _, qid = await _original(client, ENTRADA)
    descs = _descs(await _chat(qid, "patch_quote_mo", {"remove_items": ["toma"]}))
    assert any(d.startswith("Flete") for d in descs) and "Agujero toma corriente" not in descs


@pytest.mark.asyncio
@pytest.mark.parametrize("palabra,mensaje,renglon", [
    ("anafe", "agregá el anafe", "Agujero anafe"),
    ("anafe", "al final lleva anafe", "Agujero anafe"),
    ("colocación", "el cliente ahora quiere colocación", "Colocación"),
    ("toma", "poné el anafe y las tomas", "Agujero toma corriente"),
    ("colocación", "poné la colocación", "Colocación"),
    ("colocación", "es con colocación", "Colocación"),
    ("toma", "sumá las tomas", "Agujero toma corriente"),
    ("flete", "con flete", "Flete + toma medidas rosario"),
    ("flete", "poné 2 fletes", "Flete + toma medidas rosario"),
    ("pulido", "volvé a poner el pulido", "Pulido de cantos x ml"),
])
async def test_si_lo_pide_de_nuevo_se_cobra(client, palabra, mensaje, renglon):
    _, qid = await _original(client, ENTRADA)
    await _chat(qid, "patch_quote_mo", {"remove_items": [palabra]})
    assert renglon in _descs(await _chat(qid, "calculate_quote", copy.deepcopy(REPITE), mensaje))
    assert renglon in _descs(await _chat(qid, "calculate_quote", copy.deepcopy(REPITE), "cambiá el plazo"))


@pytest.mark.asyncio
@pytest.mark.parametrize("palabra,mensaje", [
    ("anafe", "no, el anafe no va"), ("anafe", "sin colocación y sin anafe"), ("anafe", "poné el zócalo y sacá el anafe"),
    ("flete", "lo lleva el cliente en un viaje"),
    ("flete", "la toma de medidas la hacemos el lunes"), ("colocación", "la colocación la hace el cliente"),
])
async def test_mencionarlo_sin_pedirlo_no_lo_vuelve_a_cobrar(client, palabra, mensaje):
    _, qid = await _original(client, ENTRADA)
    sacado = await _chat(qid, "patch_quote_mo", {"remove_items": [palabra]})
    assert _descs(await _chat(qid, "calculate_quote", copy.deepcopy(REPITE), mensaje)) == _descs(sacado)


@pytest.mark.asyncio
async def test_opciones_y_recotizar_respetan_lo_sacado(client):
    _, qid = await _original(client, dict(TODO, pileta="empotrada_cliente", pileta_qty=1, pieces=FALDON))
    sacado = await _chat(qid, "patch_quote_mo", {"remove_items": ["pileta"]})
    derivado = await _derivar(client, qid, sacado["material_name"])
    assert "Agujero y pegado pileta" not in _descs(derivado)
    assert derivado["total_ars"] == sacado["total_ars"]


@pytest.mark.asyncio
async def test_marcarlo_en_el_formulario_lo_vuelve_a_cobrar(client):
    _, qid = await _original(client, ENTRADA)
    await _chat(qid, "patch_quote_mo", {"remove_items": ["anafe", "flete"]})
    assert (await client.patch(f"/api/quotes/{qid}", json={"anafe": True})).status_code == 200
    descs = _descs(await _chat(qid, "calculate_quote", copy.deepcopy(REPITE), "recalculá"))
    assert "Agujero anafe" in descs
    assert not any(d.startswith("Flete") for d in descs)  # lo otro sigue afuera


@pytest.mark.parametrize("mensaje", [
    "sin pileta y la colocación va por cuenta del cliente", "no agregues nada y la colocación va aparte",
    "el cliente quiere cambiar el plazo y la colocación la ve después", "quiero que dejes la colocación afuera",
    "agregá 10cm de zócalo y dejá la colocación afuera", "poné 2 tomas y la colocación la hace el cliente",
    "agregá frentín y el anafe lo hace otro", "no pongas el anafe", "el cliente ya no quiere colocación",
    "poné todo en pesos y listo", "volvé a calcular todo con Dekton", "poné todo igual pero en negro brasil",
    "con la colocación hecha por el cliente",
    "te dije que no lleva colocacion, y volviste a poner la colocacion", "me volviste a cobrar el flete",
    "quiero saber por que cobraste colocacion", "ya venia con anafe el presupuesto viejo, sacalo",
    "llevate el flete del total", "el cliente lleva el flete", "el cliente retira, lleva el flete por su lado",
    "ellos ponen la colocacion", "lleva la colocacion el hermano", "el cliente dice que con colocacion se le va de precio",
    "si va con colocacion es mas caro, dejalo asi", "ojo que con el flete se pasa", "cuanto sale con colocacion?",
    "con anafe o sin anafe?", "armame otro presupuesto aparte con colocacion", "poné anafe a gas en el nombre de la obra",
    "la colocacion sacala, pone el anafe a gas en la descripcion", "sacale las tomas, con el anafe alcanza",
    "me cobraste 2 fletes", "poné el anafe y el flete, no", "poné el anafe, el flete, no", "poné el anafe, flete: sin cargo",
    "agregá el anafe, flete: a cargo del cliente", "poné flete a confirmar", "poné colocación a definir",
    "sumale el anafe y no toques nada más",
    "no lleva flete", "No lleva colocación", "no va con flete", "no es con colocación", "al final no lleva flete",
    "ahora no va con colocacion", "no, no lleva flete", "no poner flete", "No cobrar flete.", "no sumar el flete",
    "no incluir colocación", "no poner el anafe y las tomas", "poné el flete a 0", "poné 0 fletes", "que sean 0 tomas",
])
def test_frases_que_no_piden_nada_de_vuelta(mensaje):
    assert not pedidos_de_nuevo(mensaje, ["colocacion", "agujero anafe", "flete"])


@pytest.mark.parametrize("mensaje,esperado", [
    ("volvé a poner todo", {"colocacion", "agujero anafe", "flete"}),
    ("volvé a poner todo lo que sacamos", {"colocacion", "agujero anafe", "flete"}),
    ("agregá el anafe y la colocación", {"colocacion", "agujero anafe"}),
    ("poné el anafe y el flete", {"agujero anafe", "flete"}),
    ("ok, poné el flete a funes", {"flete"}),
    ("no, agregá el anafe", {"agujero anafe"}),
])
def test_frases_que_si_piden(mensaje, esperado):
    assert pedidos_de_nuevo(mensaje, ["colocacion", "agujero anafe", "flete"]) == esperado
