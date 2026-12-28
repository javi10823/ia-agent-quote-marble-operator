"""De qué cota del plano sale cada medida leída.

Solo guarda el dato (texto y posición de la cota) para poder revisar una lectura después. No avisa ni cambia
medidas: en planos bien leídos es normal que sobren cotas y que una profundidad se repita en varias piezas.
"""
from __future__ import annotations

EPS = 0.005
MAX_CANDIDATAS = 6


def _cotas_de(valor: float, cotas: list) -> list[dict]:
    """Las cotas escritas con ese valor. Si hay varias iguales no se sabe cuál fue: van todas."""
    return [{"texto": c.text, "x": round(c.x), "y": round(c.y), "vertical": bool(c.rotated)}
            for c in cotas if abs(c.value - valor) <= EPS][:MAX_CANDIDATAS]


def anotar(dual: dict, cotas: list | None) -> dict:
    """Pone `origen` en cada largo/ancho que sale de cotas y lista en `cotas_sin_usar` las que ninguno tomó."""
    if not cotas:
        return dual
    usados: list[float] = []
    for sector in dual.get("sectores") or []:
        for tramo in sector.get("tramos") or []:
            for nombre in ("largo_m", "ancho_m"):
                campo = tramo.get(nombre)
                if not isinstance(campo, dict) or not isinstance(campo.get("valor"), (int, float)):
                    continue
                # Una medida calculada trae las cotas que sumó y restó; una leída tal cual es su propia cota.
                partes, restas = campo.get("partes") or [campo["valor"]], campo.get("restas") or []
                if abs(sum(partes) - sum(restas) - campo["valor"]) > EPS:
                    continue
                grupos = [(signo, _cotas_de(v, cotas)) for signo, vals in (("+", partes), ("-", restas)) for v in vals]
                if not all(g for _, g in grupos):
                    continue  # alguna parte no está escrita en el plano: no se inventa un origen
                # `valor` queda junto a las cotas: si después se corrige la medida, se ve que ya no son de ella.
                campo["origen"] = {"valor": campo["valor"],
                                   "cotas": [{**o, "signo": signo} for signo, g in grupos for o in g]}
                usados.extend(partes + restas)
            for z in (tramo.get("zocalos") or []) + (tramo.get("frentin") or []):
                usados.extend(z[k] for k in ("ml", "alto_m") if isinstance(z.get(k), (int, float)))
    dual["cotas_sin_usar"] = sorted({c.value for c in cotas if not any(abs(c.value - u) <= EPS for u in usados)})
    return dual
