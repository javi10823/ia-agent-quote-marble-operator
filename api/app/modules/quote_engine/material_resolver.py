"""Encuentra el material del catálogo que el operador quiso decir, por cercanía.

Los briefs traen el material mal escrito, incompleto o con otro orden: «brasil uvatuba» (Verde Ubatuba),
«blanko norte», «carrara», «negro brasil». Esta función NO adivina en silencio:
- si hay un candidato claramente mejor que el resto, lo devuelve como `confiable`;
- si hay varios parecidos, devuelve los más cercanos para que el operador elija (`confiable=False`).

Cómo puntúa (función pura sobre la lista de nombres del catálogo):
- cada palabra del pedido se compara con las palabras de cada material, tolerando errores de tipeo;
- las palabras raras del catálogo («ubatuba») pesan más que las comunes («brasil», «blanco»);
- la familia dicha («granito», «silestone») filtra; las palabras de acabado que el pedido no nombró
  («leather», «fiamatado») restan: sin pedirlo, gana la variante base.
"""
from __future__ import annotations

import math
import re
import unicodedata
from difflib import SequenceMatcher

FAMILIAS = {
    "granito": "granito", "granitos": "granito",
    "marmol": "marmol", "marmoles": "marmol",
    "silestone": "silestone", "dekton": "dekton", "neolith": "neolith",
    "puraprima": "puraprima", "purastone": "purastone", "laminatto": "laminatto", "laminato": "laminatto",
}
_FAMILIA_DEL_NOMBRE = {
    "granito": "granito", "marmol": "marmol", "silestone": "silestone", "dekton": "dekton",
    "neolith": "neolith", "pura": "", "puraprima": "puraprima", "pra": "puraprima", "purastone": "purastone",
    "laminatto": "laminatto",
}
# Acabados / variantes: si el pedido no los nombra, la variante base gana.
_ACABADOS = {"leather", "fiamatado", "suede", "flameado", "satinado", "cepillado", "rugoso", "antico", "silk", "natura"}
_RUIDO = {"de", "del", "la", "el", "los", "las", "en", "y", "o", "con", "un", "una", "mm", "esp", "cm", "mesada", "mesadas",
          "isla", "cocina", "bano", "lavadero", "quincho", "material", "color"}
UMBRAL_CONFIABLE = 0.80
MARGEN_CONFIABLE = 0.12
UMBRAL_CANDIDATO = 0.45


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"pura\s*stone", "purastone", s)
    s = re.sub(r"pura\s*prima|pra\s*prima", "puraprima", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _tokens(s: str) -> list[str]:
    return [t for t in _norm(s).split() if t not in _RUIDO]


def _canon_familia(t: str) -> str:
    """«decton» → «dekton», «silestón» → «silestone»: una palabra casi igual a una familia es esa familia."""
    if t in FAMILIAS or len(t) < 5:
        return t
    mejor, clave = 0.0, t
    for f in FAMILIAS:
        if len(f) >= 5:
            r = SequenceMatcher(None, t, f).ratio()
            if r > mejor:
                mejor, clave = r, f
    return clave if mejor >= 0.8 else t


def _es_numero(t: str) -> bool:
    return bool(re.fullmatch(r"\d+(mm|cm)?", t))


def _sim(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if min(len(a), len(b)) < 4:
        return 0.0
    r = SequenceMatcher(None, a, b).ratio()
    return r if r >= 0.8 else 0.0


_CACHE: dict = {"clave": None, "items": [], "df": {}}


def _catalogo() -> list[tuple[str, str]]:
    """[(nombre, familia)] de todos los catálogos de materiales (en memoria mientras el catálogo no cambie)."""
    from app.modules.agent.tools.catalog_tool import _load_catalog
    from app.modules.quote_engine.calculator import MATERIAL_CATALOGS

    listas = [_load_catalog(cat) or [] for cat in MATERIAL_CATALOGS]
    clave = tuple(id(x) for x in listas)
    if _CACHE["clave"] == clave:
        return _CACHE["items"]
    out: list[tuple[str, str]] = []
    for cat, lista in zip(MATERIAL_CATALOGS, listas):
        for it in lista:
            nombre = str(it.get("name") or "").strip()
            if nombre:
                fam = FAMILIAS.get(_tokens(nombre)[0], "") if _tokens(nombre) else ""
                out.append((nombre, fam or cat.replace("materials-", "").split("-")[0]))
    _CACHE.update(clave=clave, items=out)
    return out


_DF: dict = {}


def _frecuencias(items: list[tuple[str, str]]) -> dict[str, int]:
    """En cuántos materiales aparece cada palabra (se calcula una vez por catálogo)."""
    k = id(items)
    if _DF.get("k") != k:
        df: dict[str, int] = {}
        for n, _f in items:
            for t in set(_tokens(n)):
                df[t] = df.get(t, 0) + 1
        _DF.update(k=k, df=df)
    return _DF["df"]


def _juntar_partidas(q: list[str], df: dict[str, int]) -> list[str]:
    """«uba tuba» → «ubatuba»: dos palabras seguidas que juntas son una palabra del catálogo."""
    out: list[str] = []
    i = 0
    while i < len(q):
        if i + 1 < len(q) and q[i] not in df and q[i + 1] not in df:
            junta = q[i] + q[i + 1]
            if any(_sim(junta, v) >= 0.85 for v in df):
                out.append(junta)
                i += 2
                continue
        out.append(q[i])
        i += 1
    return out


def _hay_palabra(q: list[str], items: list[tuple[str, str]]) -> bool:
    vocab = {t for n, _f in items for t in _tokens(n)}
    return any(_sim(t, v) > 0 for t in q for v in vocab)


def resolver_material(texto: str, catalogo: list[tuple[str, str]] | None = None) -> dict:
    r = _resolver_base(texto, catalogo)
    if not r["confiable"] and catalogo is None:
        # «liso blanco», «negro veteado»: no hay un nombre que buscar; se proponen los que calzan por color y textura.
        try:
            from app.modules.quote_engine.material_atributos import candidatos_por_atributos

            extra = candidatos_por_atributos(texto)
            if extra:
                base = r["candidatos"]
                vistos = {c["nombre"] for c in base} if any(t in FAMILIAS for t in _tokens(texto)) else set()
                if vistos:  # «granito blanco»: los que ya calzan por nombre van primero, el color completa
                    r["candidatos"] = (base + [c for c in extra if c["nombre"] not in vistos])[:6]
                else:
                    nombres = {c["nombre"] for c in extra}
                    r["candidatos"] = (extra + [c for c in base if c["nombre"] not in nombres])[:6]
        except Exception:  # noqa: BLE001
            pass
    return r


def _resolver_base(texto: str, catalogo: list[tuple[str, str]] | None = None) -> dict:
    r = _resolver(texto, catalogo, filtrar_familia=True)
    if not r["candidatos"] and any(t in FAMILIAS for t in _tokens(texto)):
        # «silestone negro brasil»: esa combinación no existe; se busca sin la familia (da «Granito Negro Brasil»,
        # pero como la familia dicha no coincide, nunca es `confiable`: se le muestra para que elija).
        r = _resolver(texto, catalogo, filtrar_familia=False)
        r["confiable"], r["nombre"] = False, None
    return r


def _resolver(texto: str, catalogo, filtrar_familia: bool) -> dict:
    """{nombre, confiable, exacto, score, candidatos:[{nombre, score}]}. Ver el docstring del módulo."""
    items = catalogo if catalogo is not None else _catalogo()
    q_all = [_canon_familia(t) for t in _tokens(texto)]
    familia = next((FAMILIAS[t] for t in q_all if t in FAMILIAS), None)
    q = [t for t in q_all if t not in FAMILIAS and not _es_numero(t)]
    vacio = {"nombre": None, "confiable": False, "exacto": False, "score": 0.0, "candidatos": []}
    if not q and not familia:
        return vacio

    norm_nombre = _norm(texto)
    for nombre, _fam in items:
        if _norm(nombre) == norm_nombre:
            return {"nombre": nombre, "confiable": True, "exacto": True, "score": 1.0, "candidatos": [{"nombre": nombre, "score": 1.0}]}

    cand_items = [(n, f) for n, f in items if not familia or not filtrar_familia or f == familia]
    if not q:  # solo dijo la familia («granito»): hay que preguntar cuál
        return {**vacio, "candidatos": [{"nombre": n, "score": 0.0} for n, _ in cand_items[:6]]}
    # rareza de cada palabra del catálogo: pesa 1/√(en cuántos materiales aparece)
    df = _frecuencias(items)
    q = _juntar_partidas(q, df)

    def peso(t: str) -> float:
        d = df.get(t)
        if d is None:  # palabra que no está en ningún material: vale como una rara
            d = 1
        return 1.0 / math.sqrt(d)

    puntajes: list[tuple[float, str]] = []
    sobran_de: dict[str, int] = {}
    fam_de = dict(cand_items)
    rara = max(q, key=peso)  # la palabra más distintiva del pedido
    rara_en: set[str] = set()
    total_q = sum(peso(t) for t in q) or 1.0
    for nombre, _fam in cand_items:
        et = [t for t in _tokens(nombre) if t not in FAMILIAS and not _es_numero(t)]
        ganado = 0.0
        usados: set[int] = set()
        for t in q:
            mejor, idx = 0.0, -1
            for i, e in enumerate(et):
                if i in usados:
                    continue
                s = _sim(t, e)
                if s > mejor:
                    mejor, idx = s, i
            if idx >= 0:
                usados.add(idx)
                ganado += peso(t) * mejor
                if t == rara:
                    rara_en.add(nombre)
        score = ganado / total_q
        sobran = [e for i, e in enumerate(et) if i not in usados]
        sobran_de[nombre] = len(sobran)
        score -= sum(0.15 if e in _ACABADOS else 0.03 for e in sobran)
        puntajes.append((score, nombre))
    puntajes.sort(key=lambda x: (-x[0], x[1]))
    cands = [{"nombre": n, "score": round(s, 3)} for s, n in puntajes if s >= UMBRAL_CANDIDATO][:5]
    if not cands:
        return vacio
    top = puntajes[0][0]
    segundo = puntajes[1][0] if len(puntajes) > 1 else 0.0
    nombre_top = puntajes[0][1]
    confiable = top >= UMBRAL_CONFIABLE and (top - segundo) >= MARGEN_CONFIABLE
    # Varios con la misma idea pero uno es EXACTAMENTE lo pedido (no le sobra nada): ese es.
    if not confiable and top >= 0.97 and sobran_de.get(nombre_top) == 0 and (top - segundo) >= 0.02 \
            and all(sobran_de.get(n, 1) > 0 for _s, n in puntajes[1:3]) \
            and all(fam_de.get(n) == fam_de.get(nombre_top) for s_, n in puntajes if s_ >= top - 0.1):
        confiable = True
    # Pocas palabras pero la más rara del pedido calza con uno solo («brasil uvatuba» → Verde Ubatuba).
    if not confiable and top >= 0.5 and (top - segundo) >= 0.15 and nombre_top in rara_en and len(rara_en) == 1:
        confiable = True
    return {"nombre": cands[0]["nombre"] if confiable else None, "confiable": confiable, "exacto": False,
            "score": round(top, 3), "candidatos": cands}


def distintiva(texto: str, catalogo: list[tuple[str, str]] | None = None) -> bool:
    """¿Alguna palabra del texto es propia de pocos materiales (≤5)? «ubatuba», «norte», «carrara» sí; «blanco», «negro» no."""
    items = catalogo if catalogo is not None else _catalogo()
    df = _frecuencias(items)
    for t in _tokens(texto):
        if t in FAMILIAS or _es_numero(t):
            continue
        if any(_sim(t, v) > 0 and d <= 5 for v, d in df.items()):
            return True
    return False
