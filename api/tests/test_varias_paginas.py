"""Un plano de varias páginas se lee hoja por hoja y sale un solo despiece."""
import io
import uuid
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus
from app.modules.agent import router as agent_router
from app.modules.quote_engine import varias_paginas
from app.modules.quote_engine.precarga_plano import precargar
from app.modules.quote_engine.scanned_plan_pieces import build_dual_result
from app.modules.quote_engine.vigia import alertas_lectura, plano_sin_leer

PLANO = Path(__file__).parent / "fixtures" / "plano_2_paginas.pdf"


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")


def _f(v):
    return {"valor": v, "status": "CONFIRMADO"}


def _lectura(tipo, largo, ancho, desc="Mesada"):
    return {"sectores": [{"id": "s1", "tipo": tipo, "ambiguedades": [], "tramos": [
        {"id": "t1", "descripcion": desc, "largo_m": _f(largo), "ancho_m": _f(ancho), "m2": _f(largo * ancho),
         "zocalos": []}]}]}


def _del_lector(largo, ancho):
    """Lo que devuelve el armado de piezas de verdad (sin modelo): el sector siempre dice «cocina»."""
    mesada = {"nombre": "Mesada", "con_pileta": True, "tramos": [{"largo": [largo], "ancho": [ancho]}]}
    return build_dual_result({"mesadas": [mesada]}, [largo, ancho])


def _pagina(*renglones):
    return {"zonas": [{"clave": "x", "renglones": list(renglones), "numeros": [], "circulos": 0}], "generales": [],
            "renglones": list(renglones)}


def test_junta_las_hojas_con_ids_unicos_y_cada_texto_en_su_ambiente():
    out = varias_paginas.juntar([(1, _lectura("cocina", 2.4, 0.6), _pagina("Pileta empotrada")),
                                 (2, _lectura("baño", 1.2, 0.5), _pagina("Pileta de apoyo"))])
    tramos = [t for s in out["sectores"] for t in s["tramos"]]
    assert [(t["id"], t["pagina"]) for t in tramos] == [("t1", 1), ("t1_p2", 2)]
    assert len({s["id"] for s in out["sectores"]}) == 2 and out["paginas_leidas"] == [1, 2]
    assert sorted(out["textos_por_ambiente"].values()) == [["Pileta de apoyo"], ["Pileta empotrada"]]
    bd = {"dual_read_result": out}
    cols: dict = {}
    precargar(bd, cols, [])
    assert sorted(v["pileta"] for v in bd["servicios_por_ambiente"].values()) == ["De apoyo", "Empotrada"]


def test_hoja_que_falla_o_sin_piezas_se_avisa_sin_perder_las_otras():
    out = varias_paginas.juntar([(1, _lectura("cocina", 2.4, 0.6), None), (2, None, None), (3, {"sectores": []}, None)])
    assert len(out["sectores"]) == 1
    avisos = " ".join(out["avisos_lectura"])
    assert "No se pudo leer la página 2" in avisos and "En la página 3" in avisos
    assert varias_paginas.juntar([(1, None, None), (2, {"error": "x"}, None)]) is None


def test_la_misma_pieza_en_dos_hojas_pide_confirmacion_y_no_se_borra():
    out = varias_paginas.juntar([(1, _lectura("cocina", 2.4, 0.6), None), (2, _lectura("cocina", 2.4, 0.6), None)])
    assert sum(len(s["tramos"]) for s in out["sectores"]) == 2
    [a] = [a for a in alertas_lectura({"dual_read_result": out}) if a["codigo"] == "PIEZA_REPETIDA"]
    assert a["severidad"] == "confirmar" and a["pieza_id"] == "t1_p2"
    # dos ambientes distintos con la misma medida son dos piezas
    otro = varias_paginas.juntar([(1, _lectura("cocina", 1.2, 0.5), None), (2, _lectura("baño", 1.2, 0.5), None)])
    assert not any(t.get("repetida_de_pagina") for s in otro["sectores"] for t in s["tramos"])


def test_prepara_la_segunda_hoja_del_ejemplo(monkeypatch):
    import pdf2image

    monkeypatch.setattr(pdf2image, "convert_from_bytes", lambda *_a, **_k: [Image.new("RGB", (100, 100), "white")])
    [hoja] = varias_paginas.preparar(PLANO.read_bytes(), 100)
    assert hoja["pagina"] == 2 and hoja["draw_bytes"] and 1.2 in hoja["cota_values"]
    assert "Pileta de apoyo" in hoja["texto"]
    assert plano_sin_leer("p.pdf", PLANO.read_bytes(), None) is None


def _pdf(paginas: int) -> bytes:
    hojas = [Image.new("RGB", (300, 300), "white") for _ in range(paginas)]
    buf = io.BytesIO()
    hojas[0].save(buf, format="PDF", save_all=True, append_images=hojas[1:])
    return buf.getvalue()


@pytest.mark.asyncio
@pytest.mark.parametrize("paginas,subido,llega", [(2, True, True), (6, True, True), (7, True, False), (7, False, True)])
async def test_el_chat_acepta_hasta_el_maximo_y_el_guardado_no_bloquea(
    client, db_session, monkeypatch, tmp_path, paginas, subido, llega,
):
    llamado = []

    async def sin_modelo(**_kw):
        llamado.append(1)
        yield {"type": "done", "content": ""}

    monkeypatch.setattr(agent_router.agent_service, "stream_chat", sin_modelo)
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    qid = str(uuid.uuid4())
    guardados = []
    if not subido:
        (tmp_path / qid / "sources").mkdir(parents=True)
        (tmp_path / qid / "sources" / "p.pdf").write_bytes(_pdf(paginas))
        guardados = [{"filename": "p.pdf", "type": "application/pdf"}]
    db_session.add(Quote(id=qid, client_name="C", project="P", material="G", status=QuoteStatus.DRAFT,
                         messages=[], source_files=guardados, quote_breakdown={}))
    await db_session.commit()
    archivo = {"plan_files": ("p.pdf", _pdf(paginas), "application/pdf")} if subido else None
    r = await client.post(f"/api/quotes/{qid}/chat", data={"message": "[DUAL_READ_CONFIRMED]{}"}, files=archivo)
    assert r.status_code == 200, r.text
    assert bool(llamado) is llega


@pytest.mark.asyncio
async def test_el_recorrido_entero_lee_las_dos_hojas(db_session, monkeypatch, tmp_path):
    """De punta a punta con el plano de ejemplo; el lector de cada hoja es de mentira."""
    import pdf2image
    from app.modules.agent import agent as agent_mod

    hojas = [_del_lector(2.4, 0.6), _del_lector(1.2, 0.5)]  # el lector real dice «cocina» en las dos
    vistas = []

    async def lector(_db, _qid, draw_bytes, **kw):
        vistas.append(kw["extracted_cota_values"])
        return hojas[len(vistas) - 1], draw_bytes, [], []

    monkeypatch.setattr(agent_mod, "_leer_hoja", lector)
    monkeypatch.setattr(pdf2image, "convert_from_bytes", lambda *_a, **_k: [Image.new("RGB", (100, 100), "white")])
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="Granito Gris Mara Extra 2 esp",
                         status=QuoteStatus.DRAFT, messages=[], quote_breakdown={}))
    await db_session.commit()
    async for _ in agent_mod.AgentService().stream_chat(
            quote_id=qid, messages=[], user_message="Adjunto el plano.", plan_bytes=PLANO.read_bytes(),
            plan_filename="plano.pdf", db=db_session):
        pass
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert len(vistas) == 2 and 2.4 in vistas[0] and 1.2 in vistas[1]
    dual = q.quote_breakdown["dual_read_result"]
    assert dual["paginas_leidas"] == [1, 2]
    assert [t["largo_m"]["valor"] for s in dual["sectores"] for t in s["tramos"]] == [2.4, 1.2]
    assert "plano_sin_leer" not in q.quote_breakdown
    assert sorted(v.get("pileta") for v in q.quote_breakdown["servicios_por_ambiente"].values()) == ["De apoyo", "Empotrada"]


def test_hoja_sin_recuadro_no_da_por_hecho_que_no_lleva_anafe():
    suelta = {"zonas": [], "generales": ["Pileta empotrada"], "renglones": ["Pileta empotrada"]}
    out = varias_paginas.juntar([(1, _lectura("cocina", 2.4, 0.6), suelta),
                                 (2, _lectura("baño", 1.2, 0.5), _pagina("Pileta de apoyo"))])
    bd = {"dual_read_result": out}
    precargar(bd, {}, [])
    assert bd["servicios_por_ambiente"]["cocina"] == {"pileta": "Empotrada"}


@pytest.mark.asyncio
@pytest.mark.parametrize("paginas,mensaje", [(7, "va el plano"), (2, "es un edificio")])
async def test_un_pdf_rechazado_no_vuelve_solo_en_el_mensaje_siguiente(
    client, db_session, monkeypatch, tmp_path, paginas, mensaje,
):
    recibidos = []

    async def sin_modelo(**kw):
        recibidos.append(kw.get("plan_filename"))
        yield {"type": "done", "content": ""}

    monkeypatch.setattr(agent_router.agent_service, "stream_chat", sin_modelo)
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="C", project="P", material="G", status=QuoteStatus.DRAFT,
                         messages=[], quote_breakdown={}))
    await db_session.commit()
    url = f"/api/quotes/{qid}/chat"
    await client.post(url, data={"message": mensaje},
                      files={"plan_files": ("largo.pdf", _pdf(paginas), "application/pdf")})
    await client.post(url, data={"message": "ok, ahora te paso otro"})
    assert recibidos == [None]
    # vuelto a subir más corto, entra y deja de estar marcado
    await client.post(url, data={"message": "va"}, files={"plan_files": ("largo.pdf", _pdf(1), "application/pdf")})
    await client.post(url, data={"message": "seguimos"})
    assert recibidos[1:] == ["largo.pdf", "largo.pdf"]


def _titulada(titulo, *renglones):
    return {"zonas": [{"clave": titulo, "renglones": list(renglones), "numeros": [], "circulos": 0}],
            "generales": [], "renglones": list(renglones)}


@pytest.mark.parametrize("segunda", ["Pileta empotrada", "Pileta de apoyo"])
def test_el_bano_de_la_segunda_hoja_no_se_funde_con_la_cocina(segunda):
    out = varias_paginas.juntar([(1, _del_lector(2.4, 0.6), _titulada("cocina", "Pileta empotrada")),
                                 (2, _del_lector(1.2, 0.5), _titulada("bano", segunda))])
    assert [s["tipo"] for s in out["sectores"]] == ["cocina", "bano"]
    bd = {"dual_read_result": out}
    precargar(bd, {}, [])
    spa = bd["servicios_por_ambiente"]
    assert spa["cocina"]["pileta"] == "Empotrada" and spa["bano"]["pileta"] == segunda.split()[-1].replace("apoyo", "De apoyo").replace("empotrada", "Empotrada")


def test_una_hoja_sin_titulo_se_avisa():
    suelta = {"zonas": [], "generales": [], "renglones": ["Pileta empotrada"]}
    out = varias_paginas.juntar([(1, _del_lector(2.4, 0.6), _titulada("cocina")), (2, _del_lector(1.2, 0.5), suelta)])
    assert any("Página 2" in a and "cocina" in a for a in out["avisos_lectura"])
    # una sola hoja sigue como siempre, sin avisos nuevos
    assert not varias_paginas.juntar([(1, _del_lector(2.4, 0.6), suelta)]).get("avisos_lectura")
