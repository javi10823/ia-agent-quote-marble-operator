"""Banco de briefs rotos (texto, sin plano): la parte DETERMINÍSTICA, sin llamar a ningún modelo.

Nació del barrido adversarial del 11/12/2026 (10 briefs con 2-3 materiales, cocina, baños, isla, quincho,
medidas y formatos mezclados). Cada caso tiene sus expectativas, medidas contra el código real. Si una expectativa
falla, falla UN test con nombre propio. Aparte, `test_porcentaje_del_banco` calcula el % de expectativas cumplidas
(piso 95 %, igual que el banco de planos, pero es otro banco: este mide briefs de texto, no planos).

La parte con el modelo real (piezas, cálculo, flete por presupuesto) vive en scripts/bench_briefs/ y se corre a mano
con tope de gasto: ver README ahí. Los problemas conocidos que todavía no tienen arreglo van como xfail estricto,
con su motivo: cuando se arreglen, el test avisa y se les saca la marca.
"""
import asyncio

import pytest

from app.modules.agent.agent import _extract_quote_info
from app.modules.quote_engine.brief_analyzer import _analyze_regex_fallback
from app.modules.quote_engine.brief_splitter import (
    alternativas_split, might_have_several_materials, number_lines, split_brief,
)
from app.modules.quote_engine.calculator import _find_flete
from app.modules.quote_engine.pileta_tipo import mezcla_piletas
from tests.bench_briefs.briefs_data import CASES, message

PISO = 0.95


def _cuerpo(i: int) -> str:
    chips, body = CASES[i]
    return chips + "\n\n" + body


def _info(i):
    return _extract_quote_info(message(i))


async def _sin_ia(_):
    raise AssertionError("las alternativas se resuelven sin llamar a la IA")


def _camino_real(i):
    """Lo que hace el agente: split_brief (no la función suelta)."""
    sp = asyncio.run(split_brief(_cuerpo(i), llm=_sin_ia))
    return [s.material for s in sp.secciones] if sp else None


def _alt(i):
    sp = alternativas_split(_cuerpo(i))
    return [s.material for s in sp.secciones] if sp else None


# (caso 1-10, nombre de la expectativa, función que devuelve True si se cumple)
CHEQUEOS = [
    (1, "cliente con apellido compuesto", lambda: _info(0)["client_name"].lower().startswith("fernandez")),
    (1, "obra = ambiente del chip (no «la obra es en Funes»)", lambda: _info(0)["project"] == "Cocina"),
    (1, "dos materiales alternativos → 2 presupuestos", lambda: _alt(0) == ["Silestone Blanco Norte", "Granito Negro Brasil Extra"]),
    (1, "«anafe 4 hornallas» no son 4 anafes", lambda: _analyze_regex_fallback(CASES[0][1])["anafe_count"] in (None, 1)),
    (1, "el agente (split_brief) arma 2 presupuestos sin IA", lambda: _camino_real(0) == ["Silestone Blanco Norte", "Granito Negro Brasil Extra"]),
    (1, "Funes tiene flete", lambda: _find_flete("Funes").get("found")),
    (2, "cliente con título y apellidos", lambda: "pozzi" in _info(1)["client_name"].lower()),
    (2, "obra = ambiente del chip", lambda: _info(1)["project"].lower().startswith("cocina")),
    (2, "tres materiales detectados", lambda: might_have_several_materials(CASES[1][1])),
    (2, "Pueblo Esther encuentra su flete", lambda: _find_flete("Pueblo Esther").get("found")),
    (3, "«Obra: Casa Sosa - Roldan» explícita no se pisa", lambda: _info(2)["project"].lower().startswith("casa sosa")),
    (3, "el material no arrastra la descripción", lambda: "mesada" not in (_info(2).get("material") or "").lower()),
    (3, "Roldán (con tilde) encuentra su flete", lambda: _find_flete("Roldán").get("found")),
    (4, "«sin anafe» = anafe NO", lambda: _analyze_regex_fallback(CASES[3][1])["anafe_count"] == 0),
    (4, "Ibarlucea tiene flete", lambda: _find_flete("Ibarlucea").get("found")),
    (5, "el material no arrastra «mesada 2»", lambda: "mesada" not in (_info(4).get("material") or "").lower()),
    (5, "plazo del chip", lambda: bool(_info(4).get("plazo"))),
    (6, "Gral Lagos encuentra «general lagos»", lambda: _find_flete("Gral Lagos").get("found")),
    (6, "tres materiales detectados", lambda: might_have_several_materials(CASES[5][1])),
    (6, "obra = «Casa completa»", lambda: _info(5)["project"].lower().startswith("casa")),
    (7, "tres alternativas → 3 presupuestos, familia heredada",
        lambda: _alt(6) == ["Granito Gris Mara Extra 2 Esp", "Granito Negro Brasil Extra", "Silestone Blanco Norte"]),
    (7, "cada alternativa lleva TODAS las piezas", lambda: all(
        "2,50 x 0,60" in alternativas_split(_cuerpo(6)).section_text(k) and "isla 2,00 x 0,95" in alternativas_split(_cuerpo(6)).section_text(k)
        for k in range(3))),
    (7, "el agente (split_brief) arma 3 presupuestos sin IA", lambda: len(_camino_real(6) or []) == 3),
    (7, "«rosario centro» → Rosario", lambda: _find_flete("rosario centro").get("found")),
    (8, "cliente con apellido compuesto y tilde", lambda: "ibañez" in _info(7)["client_name"].lower() or "ibanez" in _info(7)["client_name"].lower()),
    (8, "varios materiales detectados", lambda: might_have_several_materials(CASES[7][1])),
    (8, "Johnson doble en cocina + apoyo en lavadero/baños = piletas mezcladas", lambda: (mezcla_piletas(CASES[7][1]) or {}).get("apoyo") == 4),
    (9, "«SIN anafe» = anafe NO", lambda: _analyze_regex_fallback(CASES[8][1])["anafe_count"] == 0),
    (9, "Venado Tuerto sigue SIN flete (no se inventa)", lambda: not _find_flete("Venado Tuerto").get("found")),
    (10, "«cap. bermudez» encuentra su flete", lambda: _find_flete("cap. bermudez").get("found")),
    (10, "un párrafo con 2 materiales se parte en renglones", lambda: len(number_lines(CASES[9][1])) >= 3),
    (10, "dos materiales detectados", lambda: might_have_several_materials(CASES[9][1])),
    (11, "brief simple de 2 materiales («silestone … y en negro brasil») → Silestone + GRANITO Negro Brasil",
        lambda: _camino_real(10) == ["Silestone Blanco Norte", "Granito Negro Brasil Extra"]),
    (11, "cada material lleva mesada Y isla", lambda: all(
        "2,50 x 0,60" in alternativas_split(_cuerpo(10)).section_text(k) and "isla de 2,20" in alternativas_split(_cuerpo(10)).section_text(k)
        for k in range(2))),
    (0, "el \\r\\n del navegador no ensucia el cliente", lambda: "\r" not in _info(0)["client_name"] and ":" not in _info(0)["client_name"]),
]


@pytest.mark.parametrize("caso,nombre,chequeo", CHEQUEOS, ids=[f"caso{c}-{n[:46]}" for c, n, _ in CHEQUEOS])
def test_expectativa(caso, nombre, chequeo):
    assert chequeo(), f"caso {caso}: no se cumple «{nombre}»"


def test_porcentaje_del_banco():
    ok = 0
    fallas = []
    for caso, nombre, chequeo in CHEQUEOS:
        try:
            cumple = bool(chequeo())
        except Exception:  # noqa: BLE001
            cumple = False
        ok += cumple
        if not cumple:
            fallas.append(f"caso {caso}: {nombre}")
    pct = ok / len(CHEQUEOS)
    assert pct >= PISO, f"banco de briefs: {pct:.0%} < {PISO:.0%}. Fallan: {fallas}"
