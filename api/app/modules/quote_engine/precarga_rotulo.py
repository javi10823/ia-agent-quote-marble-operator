"""Cliente, obra y material ESCRITOS en el plano se cargan solos, marcados «Leído del plano».

Mismo criterio que `precarga_plano`: formas cerradas, y ante la duda no se carga nada. El operador manda sobre el
plano; varias opciones de material = no se elige; material sin terminación = la variante común (lo resuelve el
resolvedor: «Gris Mara» → Extra 2 esp).
"""
from __future__ import annotations

import re
import unicodedata

from app.modules.quote_engine.material_resolver import resolver_material

_FAMILIAS = r"granito|marmol|silestone|dekton|neolith|purastone|puraprima|laminatto|cuarzo|cuarcita"
_MATERIAL = re.compile(rf"(?:material ?: ?)?((?:{_FAMILIAS})(?: [a-z0-9]+){{1,4}})")
# El renglón habla de otra cosa o de alternativas: su material no es «el de la mesada».
_OTRO = re.compile(r"zocalo|revestimiento|piso|mueble|frente|alzada|\b(o|no|sin|opcion\w*|alternativa\w*|cotizar)\b|\?|a definir|a confirmar")
_CAMPOS = {"client_name": "cliente", "project": "obra"}
_VACIO = {"client_name": "", "project": "", "material": None}


def _plano(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in n if unicodedata.category(c) != "Mn")


def leer_rotulo(lineas: list[str] | None) -> dict:
    """{client_name?, project?, material?} que el texto del plano dice sin dudas."""
    vistos: dict[str, set[str]] = {"client_name": set(), "project": set()}
    materiales: list[str | None] = []
    for linea in (p for t in lineas or [] for p in str(t).splitlines()):
        partes = [p.strip() for p in re.split(r"\||·| [-–—] ", linea) if p.strip()]
        for parte in partes:
            for campo, rotulo in _CAMPOS.items():
                if m := re.fullmatch(rf"(?i){rotulo}\s*:\s*(.{{2,80}})", parte):
                    vistos[campo].add(m[1].strip())
            llano = " ".join(_plano(parte).split())
            if not re.search(rf"\b(?:{_FAMILIAS})\b", llano):
                continue
            if _OTRO.search(_plano(linea)):
                if re.search(r"\b(o|opcion\w*|alternativa\w*|cotizar)\b", _plano(linea)):
                    materiales.append(None)  # ofrece opciones: no se elige ninguno
                continue
            m = _MATERIAL.fullmatch(llano)
            r = resolver_material(m[1]) if m else {}
            materiales.append(r.get("nombre") if r.get("confiable") else None)
    out = {k: next(iter(v)) for k, v in vistos.items() if len(v) == 1}
    if len(set(materiales)) == 1 and materiales[0]:
        out["material"] = materiales[0]
    return out


def aplicar_rotulo(bd: dict, cols: dict, quote, rotulo: dict | None, pedidos: list[str]) -> None:
    """Completa en `cols` lo que nadie dijo todavía y anota `bd["datos_origen"]`. Modifica en el lugar.

    Lo leído de un plano anterior (y no cambiado a mano) se vuelve a leer."""
    antes = bd.pop("datos_origen", None) or {}
    rotulo = dict(rotulo or {})
    if re.search(rf"\b(?:{_FAMILIAS})\b", _plano(" ".join(pedidos))):
        rotulo.pop("material", None)  # el operador nombró un material: manda lo suyo
    origen: dict = {}
    for campo, vacio in _VACIO.items():
        actual = getattr(quote, campo, None)
        leido_antes = campo in antes and actual == antes[campo]
        sistema = campo == "project" and bd.get("project_source") == "inferred"
        if campo in cols or not (not actual or leido_antes or sistema):
            continue
        if valor := rotulo.get(campo):
            cols[campo] = origen[campo] = valor
            if campo == "project":
                bd["project_source"] = "plano"
        elif leido_antes:
            cols[campo] = vacio
            if campo == "project":
                bd.pop("project_source", None)
    if origen:
        bd["datos_origen"] = origen
