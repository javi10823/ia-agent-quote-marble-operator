import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from comparar_servicios import comparar  # noqa: E402

ESP = {
    "servicios": [
        {"servicio": "pegado pileta", "cantidad": 2},
        {"servicio": "colocación", "cantidad": 2.28},
        {"servicio": "flete", "cantidad": 1},
    ],
    "servicios_no_cobrados": ["anafe"],
}


def _mo(*items):
    return [{"description": d, "quantity": q} for d, q in items]


BIEN = _mo(("Agujero y pegado pileta", 2), ("Colocación", 2.28), ("Flete + toma medidas Rosario", 1))


def test_iguales_no_da_problemas_y_ignora_precio():
    assert comparar(ESP, BIEN) == []


def test_falta_un_servicio():
    mo = [i for i in BIEN if "Flete" not in i["description"]]
    assert any(p.startswith("FALTA flete") for p in comparar(ESP, mo))


def test_sobra_anafe_se_marca_como_no_cobrado():
    mo = BIEN + _mo(("Agujero anafe", 1))
    assert comparar(ESP, mo) == ["SOBRA (el taller no lo cobró) Agujero anafe x1"]


def test_cantidad_distinta():
    mo = _mo(("Agujero y pegado pileta", 1), ("Colocación", 2.28), ("Flete", 1))
    assert comparar(ESP, mo) == ["CANTIDAD pegado pileta: sistema 1, taller 2"]
