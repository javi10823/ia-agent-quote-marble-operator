"""Lo que ya está ESCRITO en el plano (o en el pedido) se carga solo en el Paso 2; no se vuelve a preguntar.

Funciones puras, sin modelo. Ante la duda no carga nada y la pregunta queda como siempre. El texto que escribió
el operador manda sobre el del plano; el dibujo (zócalos leídos) va último. El borde se pregunta siempre.
"""
from __future__ import annotations

import re
import unicodedata

from app.core import company_config
from app.modules.quote_engine.pedido import servicios_de
from app.modules.quote_engine.context_requirements import (
    ambientes_del_quote, anafe_por_ambiente, aplicar_servicios_por_ambiente,
)

_FRASES = re.compile(r"(?<!\d)\.|\.(?!\d)|[;\n|·]")
_DUDA = re.compile(r"a confirmar|a definir|consultar|opcional|\?|segun|puede ser")
_NEGADO = r"(?:\bsin|\bno (?:lleva|va|incluye|quiere|tiene))(?: \w+){{0,2}} {0}|{0}\s*:\s*no\b"
_APOYO = re.compile(r"\b(?:bacha|pileta|lavatorio|cuenco)s? (?:de |para )?apoyo\b")
_JOHNSON = re.compile(r"\b(?:pileta|bacha)\b[^,]{0,30}\b(?:johnson|luxor)\b|\b(?:johnson|luxor)\b")
_INTEGRADA = re.compile(r"\b(?:pileta|bacha)s? integrad")
_EMPOTRADA = re.compile(r"\b(?:pileta|bacha)s?\b[^,]{0,30}(?:empotrad|bajo ?mesada|pegad)")


def _plano(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in n if unicodedata.category(c) != "Mn")


def _alto_cm(frase: str) -> set[int]:
    cms = [float(x.replace(",", ".")) for x in re.findall(r"(\d+(?:[.,]\d+)?) ?cm\b", frase)]
    metros = [float(x.replace(",", ".")) * 100 for x in re.findall(r"\b(0[.,]\d+)\b", frase)]
    return {round(v) for v in cms + metros if 0 < v <= 30}  # 2,40 × 0,60 es una medida, no un alto


def leer_texto(texto: str) -> list[tuple[str, str, str]]:
    """[(servicio, valor, frase)] de lo que el texto afirma sin dudas."""
    out: list[tuple[str, str, str]] = []
    for frase in _FRASES.split(_plano(texto)):
        if not frase.strip() or _DUDA.search(frase):
            continue
        if re.search(r"\bzocalos?\b", frase):
            if re.search(_NEGADO.format(r"zocalos?"), frase):
                out.append(("zocalo", "No lleva", frase))
            else:
                altos = _alto_cm(frase)
                if len(altos) <= 1:  # sin medida escrita: el alto de Configuración
                    alto = altos.pop() if altos else round(float(company_config.get("measurements.default_zocalo_height", 0.05) or 0.05) * 100)
                    out.append(("zocalo", f"Sí, {alto} cm", frase))
        if re.search(_NEGADO.format(r"(?:pileta|bacha)s?"), frase):
            out.append(("pileta", "No lleva", frase))
        else:
            tipos = [v for rx, v in ((_APOYO, "De apoyo"), (_JOHNSON, "Johnson"), (_INTEGRADA, "Integrada"), (_EMPOTRADA, "Empotrada")) if rx.search(frase)]
            if len(tipos) == 1:
                out.append(("pileta", tipos[0], frase))
        if re.search(r"\banafes?\b", frase):
            out.append(("anafe", "No" if re.search(_NEGADO.format(r"anafes?"), frase) else "Sí", frase))
    return out


def _nombra(frase: str, amb: dict) -> bool:
    return any(re.search(rf"\b{re.escape(_plano(n))}\b", frase) for n in (amb["clave"], amb["etiqueta"]) if n)


def _del_texto(texto: str, amb: dict, unico: bool) -> dict[str, tuple[str, str]]:
    """{servicio: (valor, frase)} para un ambiente. Con varios, la frase tiene que nombrarlo. Dos valores distintos = se pregunta."""
    vistos: dict[str, set] = {}
    for srv, valor, frase in leer_texto(texto):
        if unico or _nombra(frase, amb):
            vistos.setdefault(srv, set()).add((valor, frase))
    return {srv: sorted(v)[0] for srv, v in vistos.items() if len({x[0] for x in v}) == 1}


def _zocalo_dibujado(bd: dict, sector_ids: list) -> str | None:
    altos = {
        round(float(z["alto_m"]) * 100)
        for s in ((bd.get("dual_read_result") or {}).get("sectores")) or [] if s.get("id") in sector_ids
        for t in s.get("tramos") or [] for z in t.get("zocalos") or [] if isinstance(z, dict) and z.get("alto_m")
    }
    return f"Sí, {altos.pop()} cm" if len(altos) == 1 else None


def precargar(bd: dict, cols: dict, pedido: str) -> None:
    """Completa `servicios_por_ambiente` con lo escrito y anota el origen en `bd["servicios_origen"]`. Modifica en el lugar.

    No pisa lo que ya contestó el operador. Lo que se había leído de un plano anterior se vuelve a leer."""
    ambientes = ambientes_del_quote(bd)
    if not ambientes:
        return
    spa = {k: dict(v) for k, v in (bd.get("servicios_por_ambiente") or {}).items()}
    for clave, o in (bd.pop("servicios_origen", None) or {}).items():
        sub, _, srv = clave.rpartition(".")
        if (spa.get(sub) or {}).get(srv) == o.get("valor"):
            del spa[sub][srv]
    dual = bd.get("dual_read_result") or {}
    notas = "\n".join(str(n) for n in dual.get("notas_texto_plano") or dual.get("notas_del_plano") or [])
    origen: dict = {}
    for amb in ambientes:
        unico = len(ambientes) == 1
        del_plano, del_pedido = _del_texto(notas, amb, unico), _del_texto(pedido, amb, unico)
        for srv in servicios_de(amb["clave"], amb["servicios"]):
            if srv == "borde" or (spa.get(amb["clave"]) or {}).get(srv) not in (None, ""):
                continue
            de, hallado = ("pedido", del_pedido.get(srv)) if srv in del_pedido else ("plano", del_plano.get(srv))
            if hallado is None and srv == "zocalo" and (v := _zocalo_dibujado(bd, amb["sector_ids"])):
                hallado = (v, "")
            if hallado is None:
                continue
            valor, frase = hallado
            aviso = None
            if srv == "zocalo" and re.search(r"lateral", frase):
                aviso = "El plano también pide zócalo en los laterales: revisalo en el despiece."
            if srv == "pileta" and valor == "De apoyo" and amb["clave"] == "cocina":
                aviso = "En cocina la regla es pileta empotrada, pero dice de apoyo: revisalo."
            spa.setdefault(amb["clave"], {})[srv] = (valor == "Sí") if srv == "anafe" else valor
            origen[f"{amb['clave']}.{srv}"] = {"valor": spa[amb["clave"]][srv], "de": de, **({"aviso": aviso} if aviso else {})}
    if not origen:
        return
    con_anafe = [a for a in ambientes if "anafe" in a["servicios"]]
    todos = all((spa.get(a["clave"]) or {}).get("anafe") is not None for a in con_anafe)
    aplicar_servicios_por_ambiente(bd, cols, spa, ambientes, anafe_por_amb=todos and anafe_por_ambiente(ambientes))
    bd["servicios_origen"] = origen
