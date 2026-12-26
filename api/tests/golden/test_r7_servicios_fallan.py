"""R7: si falla `servicios_para_calculo` el cálculo se corta con un error controlado, no sigue con datos incompletos."""
import pytest

from tests.golden import flujo as F
from tests.golden.limite_comun import hasta_el_calculo, sin_importe
from tests.golden.procedencia import piezas_guardadas


async def test_r7_si_falla_servicios_para_calculo_el_calculo_se_corta_con_un_error_controlado(client, golden, mundo, monkeypatch, db_engine):
    """Antes el error se tragaba y se calculaba SIN los servicios del Paso 2 (pileta/anafe/borde): un importe incompleto
    que parecía bueno. Ahora el cálculo devuelve un error y no guarda importe."""
    from app.modules.quote_engine import context_requirements as cr

    _raiz, qid, _c = await hasta_el_calculo(client, golden, monkeypatch, "r7")

    def _rompe(*a, **k):
        raise RuntimeError("falla simulada de servicios_para_calculo")

    monkeypatch.setattr(cr, "servicios_para_calculo", _rompe)
    eventos = await F.chat(client, qid, "[DUAL_READ_CONFIRMED]{}")
    assert eventos[-1]["type"] == "done"
    await sin_importe(db_engine, qid)
    calc = (await client.get(f"/api/quotes/{qid}/calculation")).json()
    assert calc["status"] != "ok" and not calc.get("lines")
