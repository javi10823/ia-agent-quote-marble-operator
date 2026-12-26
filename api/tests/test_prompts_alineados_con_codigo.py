"""Lo que el prompt/reglas le dicen al LLM no puede contradecir al código."""
import json
import re
from pathlib import Path

API = Path(__file__).resolve().parent.parent
CONTEXT = (API / "CONTEXT.md").read_text(encoding="utf-8")
BUILDINGS = (API / "rules" / "quote-process-buildings.md").read_text(encoding="utf-8")
CONFIG = json.loads((API / "catalog" / "config.json").read_text(encoding="utf-8"))


def test_flete_por_defecto_del_texto_coincide_con_la_config():
    por_defecto = CONFIG["building"]["fletes_por_defecto"]
    for name, text in (("CONTEXT.md", CONTEXT), ("quote-process-buildings.md", BUILDINGS)):
        assert not re.search(r"ceil\(piezas", text), f"{name}: sigue diciendo ceil(piezas/N), la regla es fija"
        cantidades = set(re.findall(r"(\d+) fletes por defecto", text))
        assert cantidades == {str(por_defecto)}, f"{name}: dice {cantidades}, la config usa {por_defecto}"


def test_tomas_no_se_agregan_solas():
    assert "TOMAS automaticamente" not in CONTEXT
    assert "tomas_qty" in CONTEXT


def test_tolerancia_paso1_paso2_del_texto():
    assert ">0.5 m²" not in CONTEXT
