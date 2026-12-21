"""PDF y Excel emitidos del caso 1 (A: Silestone; B: Negro Brasil) por /generate, /validate y /regenerate.

Se emiten de verdad (fpdf2 + openpyxl) en una carpeta temporal y con Drive cerrado. Los esperados son anclas escritas
a mano (derivadas en esperados/caso1.py) y, para el resto, lo que muestra la pantalla (`GET /calculation`)."""
import pytest

from tests.golden import flujo as F
from tests.golden import verifica_documentos as V
from tests.golden.test_caso1 import correr_caso1


async def _emitir(client, ids, documentos, via="generate"):
    out = {}
    for letra, qid in ids.items():
        r, pdf, xlsx = await F.generar(client, qid, via, documentos)
        assert r.status_code == 200, f"{via} {letra}: {r.status_code} {r.text}"
        out[letra] = (F.texto_pdf(pdf), F.celdas_excel(xlsx))
    return out


async def test_los_archivos_de_cada_opcion_son_los_de_su_calculo_y_no_se_mezclan(client, golden, mundo, monkeypatch, documentos):
    _raiz, ids, _ped, _antes = await correr_caso1(client, golden, mundo, monkeypatch)
    emitidos = await _emitir(client, ids, documentos)
    calcs = {letra: await F.calculo(client, qid) for letra, qid in ids.items()}

    for letra in ("A", "B"):
        pdf, xl = emitidos[letra]
        V.verificar_contra_calculo(calcs[letra], pdf, xl)

    # anclas a mano (esperados/caso1.py): A = 433.406 $ + 1.983 USD ; B = 103.232 $ + 165 USD
    assert V.totales(calcs["A"]) == (433406, 1983) and V.totales(calcs["B"]) == (103232, 165)
    pdf_a, xl_a = emitidos["A"]
    assert "SILESTONE BLANCO NORTE" in pdf_a and "3,82" in pdf_a and "USD 519" in pdf_a
    assert "Flete + toma medidas Rosario" in pdf_a and 52000 in F.numeros_ar(pdf_a)
    pdf_b, xl_b = emitidos["B"]
    assert "GRANITO NEGRO BRASIL EXTRA" in pdf_b and "USD 275" in pdf_b and "USD 165" in pdf_b
    assert "Flete + toma medidas" not in pdf_b and 52000 not in F.numeros_ar(pdf_b)       # el flete va solo en A
    assert not any("Flete + toma" in str(v) for _c, v in xl_b)

    # no se mezclan los materiales
    V.sin_materiales_ajenos(pdf_a, xl_a, ["NEGRO BRASIL"])
    V.sin_materiales_ajenos(pdf_b, xl_b, ["SILESTONE"])


@pytest.mark.parametrize("letra", ["A", "B"])
async def test_generate_validate_y_regenerate_emiten_el_mismo_contenido(client, golden, mundo, monkeypatch, documentos, letra):
    _raiz, ids, _ped, _antes = await correr_caso1(client, golden, mundo, monkeypatch)
    qid = ids[letra]
    contenido = {}
    for via in ("generate", "validate", "regenerate"):
        r, pdf, xlsx = await F.generar(client, qid, via, documentos)
        assert r.status_code == 200, f"{via}: {r.status_code} {r.text}"
        contenido[via] = (F.texto_pdf(pdf), F.celdas_excel(xlsx))
    for via in ("validate", "regenerate"):
        assert contenido[via][0] == contenido["generate"][0], f"el PDF de /{via} difiere del de /generate"
        assert contenido[via][1] == contenido["generate"][1], f"el Excel de /{via} difiere del de /generate"


async def test_g7_los_archivos_de_las_dos_opciones_llevan_su_material_y_su_flete(client, golden, mundo, monkeypatch, documentos):
    from tests.golden.test_caso7 import correr_caso7

    _raiz, ids, _ped = await correr_caso7(client, golden, mundo, monkeypatch)
    emitidos = await _emitir(client, ids, documentos)
    for letra in "AB":
        pdf, xl = emitidos[letra]
        V.verificar_contra_calculo(await F.calculo(client, ids[letra]), pdf, xl)
        # cada opción cobra SU flete (52.000) y no lleva la nota «el flete va en el principal»
        assert "Flete + toma medidas Rosario" in pdf and 52000 in F.numeros_ar(pdf), letra
        assert "una sola vez" not in pdf and not any("una sola vez" in str(v) for _c, v in xl), letra
    # anclas a mano (esperados/caso7.py): 254.055 $ en las dos; 810 USD (Silestone) y 429 USD (Negro Brasil)
    assert "PRESUPUESTO TOTAL: $254.055,00 mano de obra + USD 810 material" in emitidos["A"][0]
    assert "PRESUPUESTO TOTAL: $254.055,00 mano de obra + USD 429 material" in emitidos["B"][0]
    V.sin_materiales_ajenos(*emitidos["A"], ["NEGRO BRASIL"])
    V.sin_materiales_ajenos(*emitidos["B"], ["SILESTONE"])
