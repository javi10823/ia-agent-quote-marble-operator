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
_OTRO = re.compile(r"zocalo|revestimiento|piso|mueble|frente|alzada|umbral\w*|solia\w*|escalon\w*|antepecho\w*|\b(o|no|sin|opcion\w*|alternativa\w*|cotizar)\b|\?|a definir|a confirmar")
# Palabras de carátula: si aparecen en un nombre, el PDF pegó celdas.
_CARATULA = r"\b(planta|fecha|escala|plano|lamina|revision|dibujo|dibujante|cliente|obra|cocina|bano|lavadero|isla|vista|corte|detalle|material)\b"
_COLORES = {"blanco", "negro", "gris", "beige", "verde", "rojo", "marron", "rosa", "azul"}
_CAMPOS = {"client_name": "cliente", "project": "obra"}
_VACIO = {"client_name": "", "project": "", "material": None}


def _plano(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in n if unicodedata.category(c) != "Mn")


def _otro_material(parte: str) -> bool:
    """«Blanco Norte», «Carrara»: un material nombrado sin la familia."""
    r = resolver_material(parte)
    return r["confiable"] or any(c["score"] >= 0.9 for c in r["candidatos"])


def _material_de(llano: str) -> str | None:
    """Material de catálogo que el texto nombra ENTERO; None si sobra o falta algo (espesor, color que no existe)."""
    m = _MATERIAL.fullmatch(llano)
    if not m or re.search(r"\d ?(cm|mm)\b", llano):
        return None
    r = resolver_material(m[1])
    color_solo = set(m[1].split()[1:]) <= _COLORES  # «mármol blanco» no dice cuál
    if color_solo or not r.get("confiable") or not set(m[1].split()) <= set(_plano(r["nombre"]).split()):
        return None
    return r["nombre"]


def leer_rotulo(lineas: list[str] | None) -> dict:
    """{client_name?, project?, material?} que el texto del plano dice sin dudas."""
    vistos: dict[str, set[str]] = {"client_name": set(), "project": set()}
    materiales: list[str | None] = []
    renglones = [p for t in lineas or [] for p in str(t).splitlines()]
    ofrece = any(re.search(r"\b(opcion\w*|alternativa\w*|cotizar)\b", _plano(r)) for r in renglones)
    for linea in renglones:
        for celda in (c.strip() for c in re.split(r"\||·|;", linea) if c.strip()):
            rotulado = re.fullmatch(r"(?i)(cliente|obra)\s*:\s*(.{2,80})", celda)
            if rotulado:
                valor = rotulado[2].strip()
                # otro «algo:» pegado = celdas unidas por el PDF: no se sabe dónde termina
                campo = "client_name" if rotulado[1].lower() == "cliente" else "project"
                llano = _plano(valor)
                if (":" not in valor and len(re.findall(r"[a-z]", llano)) >= 2 and not re.search(r"a definir|a confirmar|\?|__", llano)
                        and not re.search(_CARATULA, llano) and not (campo == "client_name" and re.search(r"\d", llano))):
                    vistos[campo].add(valor)
                continue
            for parte in (p.strip() for p in re.split(r" [-–—/] ", celda) if p.strip()):
                llano = " ".join(_plano(parte).split())
                if not re.search(rf"\b(?:{_FAMILIAS})\b", llano):
                    if _otro_material(llano.rsplit(":", 1)[-1].strip()):
                        materiales.append(None)
                elif _OTRO.search(_plano(linea)):
                    if re.search(r"\bo\b", _plano(linea)):
                        materiales.append(None)
                else:
                    materiales.append(_material_de(llano))
    out = {k: next(iter(v)) for k, v in vistos.items() if len(v) == 1}
    if not ofrece and len(set(materiales)) == 1 and materiales[0]:
        out["material"] = materiales[0]
    return out


def _cliente_escrito(pedidos: list[str]) -> str:
    """El nombre de «Cliente: X» que escribió el operador (así llega el campo del Paso 1). Solo con dos puntos y
    al principio de un renglón: «el cliente trae la pileta» no nombra a nadie."""
    for texto in reversed(pedidos):
        if m := re.search(r"(?im)^[ \t]*client[ea][ \t]*:[ \t]*([^·|,\n]{2,80})", texto):
            return m[1].strip()
    return ""


def aplicar_rotulo(bd: dict, cols: dict, quote, rotulo: dict | None, pedidos: list[str], analisis: dict | None = None) -> None:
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
        if campo == "client_name" and (tecleado := _cliente_escrito(pedidos)):
            cols[campo] = tecleado  # el operador lo escribió: gana al rótulo del plano
            continue
        dicho = str((analisis or {}).get(campo) or "").strip() if leido_antes else ""
        if dicho:  # lo del plano anterior cede ante lo que ahora dice el pedido
            cols[campo] = dicho
            if campo == "project":
                bd.pop("project_source", None)
        elif valor := rotulo.get(campo):
            cols[campo] = origen[campo] = valor
            if campo == "project":
                bd["project_source"] = "plano"
        elif leido_antes:
            cols[campo] = vacio
            if campo == "project":
                bd.pop("project_source", None)
    if origen:
        bd["datos_origen"] = origen
