"""Separa un brief de texto con VARIOS materiales en un brief por material.

El sistema calcula un solo material por presupuesto. Cuando el brief pide cocina en Silestone,
lavadero en Granito y baño en Purastone, hay que armar tres presupuestos, cada uno con SU brief.
Si no, el modelo lee todo junto y mezcla piezas y servicios entre sectores (prueba 30/11).

La IA solo AGRUPA números de línea: no reescribe nada. El código verifica que cada línea del brief
quede en exactamente un grupo; si falta alguna o el resultado no sirve, no se separa (se devuelve
None y todo sigue como antes). Las funciones de este módulo son puras salvo `split_brief`.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from app.core.modelos import params_de_llamada, texto_de
from app.modules.usage.registro import registrar_uso

logger = logging.getLogger(__name__)

_CHIP = re.compile(r"(?i)^\s*(cliente|ambiente|plazo):(\s*\S.*)?$")
_MATERIAL_WORD = re.compile(
    r"\b(silestone|dekton|neolith|puraprima|pura\s*prima|purastone|pura\s*stone|laminatto|granito|m[aá]rmol|marmol|cuarzo"
    r"|negro\s+brasil|gris\s+mara|negro\s+absoluto|blanco\s+norte)\b"
    r"((?:\s+[A-Za-zÁÉÍÓÚÑáéíóúñ0-9]+){0,3})",
    re.IGNORECASE,
)
_MATERIAL_WORD_SOLA = re.compile(
    r"\b(silestone|dekton|neolith|puraprima|pura\s*prima|purastone|pura\s*stone|laminatto|granito|m[aá]rmol|marmol|cuarzo"
    r"|negro\s+brasil|gris\s+mara|negro\s+absoluto|blanco\s+norte)\b",
    re.IGNORECASE,
)
_SIGUIENTE = re.compile(r"[ \t]+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9]+)")  # no cruza al renglón siguiente
_STOP = {"mesada", "mesadas", "isla", "tramo", "alzada", "zocalo", "zócalo", "pileta", "cocina", "lavadero", "quincho", "bano", "baño", "en", "de", "en", "para", "con", "y", "o", "a", "el", "la", "los", "las", "un", "una", "20mm", "2cm", "esp", "mm", "cm", "20", "2"}


def material_mentions(text: str) -> set[str]:
    """Materiales distintos nombrados en el texto, por cercanía con el catálogo."""
    return {n.lower() for _i, _f, n in _menciones(text or "")}


def might_have_several_materials(text: str) -> bool:
    keys = material_mentions(text)
    # «granito» solo no cuenta como un material distinto de «granito gris mara».
    concretos = {k for k in keys if len(k.split()) > 1 or k.split()[0] not in {"granito", "marmol", "mármol", "cuarzo"}}
    return len(concretos) >= 2


_FAMILIAS = {"silestone", "dekton", "neolith", "puraprima", "purastone", "laminatto", "granito", "marmol", "mármol", "cuarzo"}
_CONECTOR = re.compile(r"^\s*(?:,|/|\+|\by\b|\be\b|\bo\b)?\s*(?:(?:en|con)\s+)?(?:(?:un|una|el|la|otro|otra)\s+)?$", re.IGNORECASE)


_PALABRA = re.compile(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]+")
_UNIDA = re.compile(r"^\s*(?:,|/|\+|\by\b|\be\b|\bo\b)\s*(?:(?:en|con)\s+)?$", re.IGNORECASE)


def _menciones(text: str) -> list[tuple[int, int, str]]:
    """(inicio, fin, nombre) de cada material nombrado.

    Se detecta por CERCANÍA contra el catálogo, no con una lista fija: «brasil uvatuba» es «Granito Verde
    Ubatuba» aunque nadie lo haya escrito antes. Una frase cuenta como material si calza con alguno del
    catálogo, y las que no traen la familia («negro brasil») solo si van unidas por «y/o/,/en» a otra mención.
    Si el catálogo no alcanza a decidir cuál es, queda con lo que escribió el operador (el Paso 2 pregunta).
    """
    from app.modules.quote_engine.material_resolver import FAMILIAS as _FAM, distintiva, resolver_material

    words = [(m.start(), m.end(), m.group()) for m in _PALABRA.finditer(text or "")]
    runs: list[dict] = []
    i = 0
    while i < len(words):
        if words[i][2].lower() in _STOP:
            i += 1
            continue
        pick = None
        for L in (3, 2, 1):
            v = words[i:i + L]
            if len(v) < L or any(text[a[1]:b[0]].strip(" \t") for a, b in zip(v, v[1:])):
                continue
            if any(x[2].lower() in _STOP for x in v):
                continue
            frase = " ".join(x[2] for x in v)
            tiene_fam = any(_norm_fam(x[2]) in _FAM for x in v)
            solo_fam = L == 1 and tiene_fam
            r = resolver_material(frase)
            top = (r["candidatos"] or [{"score": 0}])[0]["score"]
            if solo_fam or (r["candidatos"] and top >= 0.5 and (tiene_fam or distintiva(frase))):
                nombre = r["nombre"] if r["confiable"] and r["nombre"] else frase
                pick = {"ini": v[0][0], "fin": v[-1][1], "nombre": nombre.title(), "fam": tiene_fam, "n": L, "conf": bool(r["confiable"])}
                break
        if pick:
            runs.append(pick)
            i += pick["n"]
        else:
            i += 1
    # sin la familia solo valen si están unidas por «y/o/,» a otra mención (descarta «zona norte»)
    ok = []
    for r in runs:
        if r["fam"] or (r["n"] >= 2 and r["conf"]):  # «gris mara» ya es un material entero
            ok.append(r)
            continue
        for o in runs:
            if o is r:
                continue
            a, b = (o, r) if o["fin"] <= r["ini"] else (r, o)
            if a["fin"] <= b["ini"] and _UNIDA.match(text[a["fin"]:b["ini"]]):
                ok.append(r)
                break
    ok.sort(key=lambda r: r["ini"])
    return [(r["ini"], r["fin"], r["nombre"]) for r in ok]


def _norm_fam(w: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode().lower()


_DESCRIPTORES = {"brillitos", "brillos", "brillante", "glitter", "granulado", "moteado", "punteado", "liso", "lisos", "veteado", "veteados"}
_COLORES_SUELTOS = {"blanco", "blancos", "negro", "negros", "gris", "grises", "beige", "crema", "marron", "verde", "azul"}
_FRAGMENTO_EN = re.compile(r"\ben\s+(?:el\s+|la\s+|los\s+|las\s+)?([A-Za-zÁÉÍÓÚÑáéíóúñ ]{3,40}?)(?=\s*[,.;:()]|\s*$|\s+(?:con|sin|q|que)\b)", re.IGNORECASE)


def _material_de_alternativa(linea: str, ini: int, nombre: str) -> str:
    """«blanco» suelto, dicho junto a «el cuarzo con brillitos»: se arma «Blanco con brillitos» para poder buscarlo."""
    if nombre.lower() not in _COLORES_SUELTOS:
        return nombre
    desc = [w for w in _PALABRA.findall(linea[:ini]) if w.lower() in _DESCRIPTORES]
    return f"{nombre} con {' '.join(desc)}" if desc else nombre


def _pide_atributos(frag: str) -> bool:
    from app.modules.quote_engine.material_atributos import pide_atributos

    return pide_atributos(frag) is not None


def _material_fijo(linea: str, excluir: set[str]) -> str | None:
    """Material que una línea (fuera de las alternativas) pide para SU ambiente: «baños: 2 mesadas de 1,20 en travertino»."""
    from app.modules.quote_engine.material_resolver import distintiva, resolver_material

    for m in _FRAGMENTO_EN.finditer(linea):
        frag = m.group(1).strip()
        if not frag or frag.lower() in excluir or any(w.lower() in _STOP for w in frag.split()):
            continue
        if frag.lower() in _COLORES_SUELTOS:
            continue
        r = resolver_material(frag)
        top = (r["candidatos"] or [{"score": 0}])[0]["score"]
        # «travertino» solo calza con 4 del catálogo: es claramente un material, el Paso 2 pregunta cuál.
        if top >= 0.9 and not _pide_atributos(frag):
            return r["nombre"] if r["confiable"] and r["nombre"] else frag.title()
    return None


def _cadena_en_linea(linea: str) -> tuple[int, int, list[str]] | None:
    """(inicio, fin, nombres) si la línea nombra DOS o más materiales unidos solo por conectores («A o en B»)."""
    men = _menciones(linea)
    if len(men) < 2:
        return None
    nombres: list[str] = []
    for _, _, n in men:
        if n.lower() not in [x.lower() for x in nombres]:
            nombres.append(n)
    concretos = [n for n in nombres if len(n.split()) > 1 or n.split()[0].lower() not in {"granito", "marmol", "mármol", "cuarzo"}]
    if len(concretos) < 2 or len(nombres) != len(men):
        return None
    for a, b in zip(men, men[1:]):
        if not _CONECTOR.match(linea[a[1]:b[0]]):
            return None
    return men[0][0], men[-1][1], nombres


def _reemplazar_cadena(linea: str, ini: int, fin: int, nombre: str) -> str:
    prefijo = re.sub(r"(?i)\b(?:en|con)\s+$", "", linea[:ini])
    resto = re.sub(r"(?i)\s*\(\s*cotizar\s+(?:las\s+)?(?:2|dos|ambas)\s*\)", "", linea[fin:])
    return (prefijo + ("en " if prefijo.rstrip() != linea[:ini].rstrip() else "") + nombre + resto).strip()


def alternativas_split(text: str) -> "Split | None":
    """El brief nombra DOS materiales para las mismas piezas («mesada de 1,20 x 0,60 en silestone y en mármol»).

    No hay líneas que repartir: cada material lleva TODAS las piezas. Solo aplica si las menciones forman
    una cadena unida por conectores («y», «e», «o», «,», «/», «en») sin medidas ni otras palabras en el medio;
    si los materiales aparecen en lugares distintos del texto, es el caso de siempre (la IA separa por líneas).

    Si otras líneas piden OTRO material para su ambiente («baños: … en travertino»), esas líneas no entran a las
    opciones: van en su propio presupuesto, y las líneas sin material (pileta, plazo…) valen para todos.
    """
    lines = number_lines(text)
    chips = chip_line_indexes(lines)
    body_idx = [i for i, l in enumerate(lines) if i not in chips and l.strip()]
    if not body_idx:
        return None
    body = "\n".join(lines[i] for i in body_idx)
    men = _menciones(body)
    nombres: list[str] = []
    for _, _, n in men:
        if n.lower() not in [x.lower() for x in nombres]:
            nombres.append(n)
    concretos = [n for n in nombres if len(n.split()) > 1 or n.split()[0].lower() not in {"granito", "marmol", "mármol", "cuarzo"}]
    if len(men) < 2 or len(concretos) < 2 or len(nombres) != len(men):
        return None
    for a, b in zip(men, men[1:]):
        if not _CONECTOR.match(body[a[1]:b[0]]):
            return None
    ini, fin = men[0][0], men[-1][1]
    # línea (índice en `lines`) donde está la cadena de opciones
    acumulado, linea_alt = 0, body_idx[0]
    for i in body_idx:
        if acumulado + len(lines[i]) >= ini:
            linea_alt = i
            break
        acumulado += len(lines[i]) + 1
    materiales = [_material_de_alternativa(body, ini, n) for n in nombres]
    # líneas que piden OTRO material para su ambiente
    fijas = {}
    for i in body_idx:
        if i == linea_alt:
            continue
        mat = _material_fijo(lines[i], {n.lower() for n in nombres})
        if mat and mat.lower() not in [m.lower() for m in materiales]:
            fijas[i] = mat
    pre = "\n".join(lines[i] for i in chips)

    def _armar(indices: list[int], texto_alt: str | None) -> str:
        cuerpo = "\n".join(texto_alt if (i == linea_alt and texto_alt is not None) else lines[i] for i in indices)
        return (pre + "\n\n" if pre else "") + cuerpo.strip()

    resto = [i for i in body_idx if i not in fijas]
    textos: list[str] = []
    secciones: list[Section] = []
    for n, mat in zip(nombres, materiales):
        ini_l = body.index(lines[linea_alt]) if lines[linea_alt] in body else 0
        rel = ini - ini_l
        rel_fin = fin - ini_l
        textos.append(_armar(resto, _reemplazar_cadena(lines[linea_alt], max(rel, 0), max(rel_fin, 0), mat)))
        secciones.append(Section(nombre="", material=mat, lineas=resto, alternativa=True))
    por_material: dict[str, list[int]] = {}
    for i, mat in fijas.items():
        por_material.setdefault(mat, []).append(i)
    comunes = [i for i in body_idx if i not in fijas and i != linea_alt]
    for mat, idxs in por_material.items():
        etiqueta = (lines[idxs[0]].split(":", 1)[0].strip() if ":" in lines[idxs[0]] else "")[:30]
        textos.append(_armar(sorted(set(comunes) | set(idxs)), None))
        secciones.append(Section(nombre=etiqueta.title(), material=mat, lineas=sorted(set(comunes) | set(idxs))))
    return Split(lineas=lines, chips=chips, comun=[], secciones=secciones, textos=textos)


def _alternativa(palabras) -> str:
    """«a|b|c» para una regex, de la más larga a la más corta (que «baños» gane a «baño»)."""
    return "|".join(re.escape(str(p)) for p in sorted({str(p) for p in palabras if str(p).strip()}, key=len, reverse=True))


def _sinonimos_ambiente() -> list[str]:
    """Todas las palabras que nombran un ambiente (cocina, isla, vanitory…): salen de la config, no del código."""
    from app.modules.quote_engine.context_requirements import ambientes_config

    return [str(s) for v in ambientes_config().values() for s in (v.get("sinonimos") or [])]


def _lista_config(clave: str) -> list[str]:
    from app.modules.quote_engine.context_requirements import contexto_por_ambiente_config

    raw = contexto_por_ambiente_config().get(clave)
    return [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []


def quitar_conectores_finales(texto: str) -> str:
    """«granito negro boreal y» → «granito negro boreal»: los conectores al final (`conectores_finales_material`) no son
    parte del nombre de un material."""
    pal = _alternativa(_lista_config("conectores_finales_material"))
    t = (texto or "").strip(" ,;.")
    return re.sub(rf"(?i)(?:\s+(?:{pal}))+$", "", t).strip(" ,;.") if pal else t


def frase_mismo_material(linea: str) -> bool:
    """El renglón dice «mismo material», «igual», «lo mismo»… (frases de `contexto_por_ambiente.frases_mismo_material`)."""
    frases = _alternativa(_lista_config("frases_mismo_material"))
    return bool(frases) and bool(re.search(rf"(?i)(?<!\w)(?:{frases})(?!\w)", linea or ""))


_CON_MEDIDAS = re.compile(r"\d\s*(?:x|por)\s*\d|\d[\d,.]*\s*(?:m|mts|metros)\b", re.I)


def _grupo_de_medidas(linea: str, grupos: dict[int, list[int]], lines: list[str]) -> int | None:
    """Cabecera del grupo al que pertenece una línea CON MEDIDAS que no tiene material propio.

    Se asigna al único grupo cuya cabecera nombra el mismo ambiente que la línea (los sinónimos salen de la config).
    Si no hay ninguno, o hay más de uno, no se adivina: devuelve None y el pedido lo lee la IA. Una línea con
    medidas nunca va a las líneas comunes: se copiaría al texto de todos los presupuestos (el vanitory recibía la
    mesada de la cocina)."""
    from app.modules.quote_engine.context_requirements import ambientes_en_linea

    mios = {c for c, _p in ambientes_en_linea(linea)}
    if not mios:
        return None
    candidatos = [h for h in grupos if mios & {c for c, _p in ambientes_en_linea(lines[h])}]
    return candidatos[0] if len(candidatos) == 1 else None


def _cantidad_de_opciones(linea: str) -> tuple[int, re.Match | None]:
    """«dos opciones de mármol barato» → (2, match). La palabra→número sale de la config."""
    from app.modules.quote_engine.context_requirements import numeros_opciones

    nums = numeros_opciones()
    if not nums:
        return 0, None
    pal = "|".join(re.escape(k) for k in sorted(nums, key=len, reverse=True))
    m = re.search(rf"(?i)\b({pal})\s+opciones\s+(?:de|en)\s+", linea)
    if not m:
        return 0, None
    return int(nums.get(m.group(1).lower(), 0) or 0), m


def alternativas_por_linea(text: str) -> "Split | None":
    """Un renglón por ambiente, y alguno con «A y B» (o «A o B»): cada ambiente es lo suyo, sin pasar por la IA.

    «cocina de 2 x 0,60 en A y un granito blanco, isla en el mismo material que la cocina y vanitory en C y D»
    → cocina + isla en A, cocina + isla en B, vanitory en C, vanitory en D. La línea que dice «mismo material que
    la cocina» viaja con la cocina; las líneas sin material (colocación, plazo…) valen para todos.
    Una línea con medidas que no trae material ni referencia va al grupo del mismo ambiente; nunca a las comunes.
    «vanitory, dos opciones de mármol» se abre en dos presupuestos (el material se elige en el Paso 2).
    Devuelve None si no hay al menos un ambiente con opciones y otro renglón con material (lo demás lo resuelve
    la IA o `alternativas_split`)."""
    from app.modules.quote_engine.context_requirements import ambiente_de_cabecera, ambientes_en_linea

    lines = number_lines(text)
    chips = chip_line_indexes(lines)
    body_idx = [i for i, l in enumerate(lines) if i not in chips and l.strip()]
    cadenas = {i: _cadena_en_linea(lines[i]) for i in body_idx}
    con_material = [i for i in body_idx if cadenas[i] or len(_menciones(lines[i])) == 1]
    # Se arranca con «A y B» de materiales, con «dos opciones de…», o cuando cada ambiente trae SU material (≥2
    # renglones con material y todos nombran un ambiente): así un pedido escrito de corrido también va por ambiente.
    por_ambiente = len(con_material) >= 2 and all(ambientes_en_linea(lines[i]) for i in con_material)
    con_opciones = any(_cantidad_de_opciones(lines[i])[0] >= 2 for i in con_material if not cadenas[i])
    if not (any(cadenas.values()) or por_ambiente or con_opciones) or (len(con_material) < 2 and not con_opciones):
        return None
    # cada línea con material encabeza su grupo; la que dice «mismo material que X» se une al grupo de X
    grupos: dict[int, list[int]] = {i: [i] for i in con_material}
    comunes: list[int] = []
    con_medidas: list[int] = []
    for i in body_idx:
        if i in grupos:
            continue
        ref = _referido(lines[i])
        if ref is not None:
            dest = _cabecera_de(ref, con_material, lines)
            if dest is not None:
                grupos[dest].append(i)
                continue
        if (_CON_MEDIDAS.search(lines[i]) or ambientes_en_linea(lines[i])) and frase_mismo_material(lines[i]):
            # «isla de 1 x 1 igual» / «lo mismo»: hereda el material de la cabecera que tiene arriba
            antes = [h for h in con_material if h < i]
            if antes:
                grupos[antes[-1]].append(i)
                continue
        if _CON_MEDIDAS.search(lines[i]):
            con_medidas.append(i)  # se reparte cuando ya están todas las cabeceras
            continue
        comunes.append(i)
    for i in con_medidas:
        dest = _grupo_de_medidas(lines[i], grupos, lines)
        if dest is None:
            return None  # una pieza con medidas sin material ni ambiente claro: no se adivina, que lo lea la IA
        grupos[dest].append(i)
    pre = "\n".join(lines[i] for i in chips)
    textos: list[str] = []
    secciones: list[Section] = []
    usadas: dict[str, int] = {}
    for orden, (cab, idxs) in enumerate(grupos.items(), start=1):
        idxs = sorted(idxs)
        cad = cadenas[cab]
        mencion = _menciones(lines[cab])[0] if not cad else None
        opciones = cad[2] if cad else [mencion[2]]
        ini = cad[0] if cad else mencion[0]
        fin = cad[1] if cad else mencion[1]
        elegir = False
        n_op, m_op = (0, None) if cad else _cantidad_de_opciones(lines[cab])
        if n_op >= 2:
            opciones, elegir = [opciones[0]] * n_op, True
        amb = ambiente_de_cabecera(lines[cab], usadas)
        etiquetas: list[str] = []
        vistas: list[str] = []
        for i in idxs:
            a = amb if i == cab else ambiente_de_cabecera(lines[i], {})
            if a and a["base"] not in vistas:
                vistas.append(a["base"])
                etiquetas.append(a["etiqueta"])
        base = " + ".join(etiquetas) or "Material"
        for k, nombre in enumerate(opciones, 1):
            mat = _material_de_alternativa(lines[cab], ini, nombre) if cad else nombre
            linea_cab = _reemplazar_cadena(lines[cab], ini, fin, mat) if cad else lines[cab]
            if elegir and m_op is not None:  # «dos opciones de mármol» → «en mármol»: cada presupuesto lleva UNA
                linea_cab = linea_cab[:m_op.start()] + "en " + linea_cab[m_op.end():]
            cuerpo = [(linea_cab if i == cab else lines[i]) for i in sorted(set(idxs) | set(comunes))]
            textos.append((pre + "\n\n" if pre else "") + "\n".join(cuerpo).strip())
            secciones.append(Section(
                nombre=f"{base} opción {k}" if len(opciones) > 1 else base, material=mat,
                lineas=idxs, alternativa=len(opciones) > 1, elegir_material=elegir,
                ambiente_clave=(amb or {}).get("clave", ""), ambiente_etiqueta=(amb or {}).get("etiqueta", ""),
                ambiente_orden=orden, orden_material=k - 1, ambiente_pieza=(amb or {}).get("pieza", ""),
            ))
    return Split(lineas=lines, chips=chips, comun=comunes, secciones=secciones, textos=textos)


@dataclass
class Section:
    nombre: str
    material: str
    lineas: list[int]
    # Es una opción entre materiales («en A o en B»): el cliente elige UNA, así que lleva su propio flete.
    alternativa: bool = False
    # «dos opciones de mármol»: el brief no dice cuál; se elige en el Paso 2.
    elegir_material: bool = False
    # Ambiente del pedido que arma este presupuesto (clave única: «cocina», «bano», «bano-2»), con su etiqueta, su
    # lugar en el pedido y el lugar del material dentro del ambiente. Vacío si el splitter no lo pudo saber.
    ambiente_clave: str = ""
    ambiente_etiqueta: str = ""
    ambiente_orden: int = 0
    orden_material: int = 0
    # La palabra que usó el brief para el ambiente («Vanitory»): nombra la pieza si no trae medida.
    ambiente_pieza: str = ""


@dataclass
class Split:
    lineas: list[str]
    chips: list[int]
    comun: list[int]
    secciones: list[Section] = field(default_factory=list)
    # Solo en el modo «alternativas» (mismas piezas en varios materiales): el brief completo de cada material.
    textos: list[str] | None = None

    def section_text(self, i: int) -> str:
        """Brief del presupuesto i: chips + líneas comunes + las líneas de SU sección, en el orden original."""
        if self.textos is not None:
            return self.textos[i]
        keep = set(self.chips) | set(self.comun) | set(self.secciones[i].lineas)
        out: list[str] = []
        for n in sorted(keep):
            out.append(self.lineas[n])
            if n in self.chips and (n + 1) not in keep and self.chips and n == max(self.chips):
                out.append("")  # la pantalla separa los chips del brief con una línea en blanco
        txt = "\n".join(out)
        return re.sub(r"\n{3,}", "\n\n", txt).strip()


def number_lines(text: str) -> list[str]:
    """Líneas del brief. Un renglón con medidas que pide varios ambientes («cocina de 2 x 0,60 en A, isla de 2 x 1 en el
    mismo y vanitory de 1,20 x 0,55 en B») se parte por ambiente; después un párrafo largo con varios materiales se
    parte en «;» y «. ». Sin esto, un brief escrito de corrido (un solo renglón) nunca se separaba y un sector se perdía."""
    out: list[str] = []
    for l in (text or "").split("\n"):
        l = l.rstrip("\r")  # «\r\n» de Windows: el retorno no es parte del renglón
        largo = len(l) > 120 and len(material_mentions(l)) >= 2 and not _CHIP.match(l)  # se mide en el renglón entero
        for p in _partir_por_ambiente(l):
            if largo:
                partes = [x for x in re.split(r"(?<=;)\s+|(?<=[a-z0-9]{4}\.)\s+", p, flags=re.IGNORECASE) if x.strip()]
                out.extend(partes or [p])
            else:
                out.append(p)
    return out


def _corte_por_ambiente() -> "re.Pattern | None":
    """Dónde empieza el ambiente siguiente: una coma/punto y coma/punto (o una «y»/«e») y la palabra de un ambiente.

    Los sinónimos de ambiente salen de `contexto.ambientes` y los conectores de `contexto_por_ambiente.conectores_ambiente`.
    Un punto entre dígitos («2.60») no corta."""
    pal = _alternativa(_sinonimos_ambiente())
    conectores = _lista_config("conectores_ambiente")
    signos = [c for c in conectores if not c.isalnum()]
    palabras = [c for c in conectores if c.isalnum()]
    if not pal or not (signos or palabras):
        return None
    sig = "|".join((r"\.(?!\d)" if c == "." else re.escape(c)) for c in signos)
    pa = _alternativa(palabras)
    union = rf"(?:(?:{pa})\s+)?" if pa else ""
    ramas = []
    if sig:
        ramas.append(rf"\s*(?:{sig})\s*{union}")
    if pa:
        ramas.append(rf"\s+(?:{pa})\s+")
    return re.compile(rf"(?:{'|'.join(ramas)})(?=(?:{pal}))", re.IGNORECASE)


def _partir_por_ambiente(linea: str) -> list[str]:
    if _CHIP.match(linea) or not re.search(r"\d", linea) or len(material_mentions(linea)) < 2:
        return [linea]
    corte = _corte_por_ambiente()
    cortes = list(corte.finditer(linea)) if corte else []
    if not cortes:
        return [linea]
    partes, ini = [], 0
    for m in cortes:
        partes.append(linea[ini:m.start()])
        ini = m.end()
    partes.append(linea[ini:])
    partes = [p.strip(" ,;") for p in partes if p.strip(" ,;")]
    # solo vale si cada parte trae medidas: «y vanitory» sin medidas no es otro ambiente
    return partes if len(partes) >= 2 and all(re.search(r"\d", p) for p in partes) else [linea]


def chip_line_indexes(lines: list[str]) -> list[int]:
    """La primera línea «Cliente: X · Ambiente: Y · Plazo: Z» seguida de una línea en blanco."""
    if len(lines) >= 2 and lines[1].strip() == "":
        segs = [s.strip() for s in lines[0].split(" · ")]
        if segs and all(_CHIP.match(s) for s in segs):
            return [0]
    return []


class RepartoInvalido(Exception):
    """El modelo contestó, pero su reparto del pedido no cierra (renglón que no existe, renglón sin grupo, JSON roto).

    Cotizar igual con «un solo ambiente con todo el brief» mete todos los renglones (el baño también) en el material de
    la primera sección. Con la pantalla por ambiente se pide una aclaración y no se cotiza nada (`split_pedido`)."""


def reparto_invalido(lines: list[str], data: object) -> bool:
    """¿La respuesta del modelo NO sirve? (distinto de «una sola sección con todo», que es un pedido de un material)."""
    if not isinstance(data, dict) or not isinstance(data.get("secciones"), list) or not data["secciones"]:
        return True
    n = len(lines)
    chips = chip_line_indexes(lines)
    asignadas = set(chips) | {i for i, l in enumerate(lines) if not l.strip()}
    for campo in [data.get("comun"), *[x.get("lineas") if isinstance(x, dict) else None for x in data["secciones"]]]:
        for i in campo if isinstance(campo, list) else []:
            if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < n:
                return True          # un renglón que no existe
            asignadas.add(i)
    return any(i not in asignadas for i in range(n))   # un renglón con texto quedó sin grupo


def build_split(lines: list[str], data: object) -> Split | None:
    """Valida lo que devolvió la IA. None si algo no cierra (nada se separa)."""
    if not isinstance(data, dict):
        return None
    n = len(lines)
    chips = chip_line_indexes(lines)
    blank = {i for i, l in enumerate(lines) if not l.strip()}

    def _ints(v) -> list[int]:
        out: list[int] = []
        for x in v if isinstance(v, list) else []:
            if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < n:
                out.append(x)
        return out

    comun = [i for i in _ints(data.get("comun")) if i not in chips and i not in blank]
    taken = set(chips) | set(comun) | blank
    secciones: list[Section] = []
    for raw in data.get("secciones") if isinstance(data.get("secciones"), list) else []:
        if not isinstance(raw, dict):
            continue
        mine = []
        for i in _ints(raw.get("lineas")):
            if i not in taken:  # una línea ya asignada (comun u otra sección) no se repite
                mine.append(i)
                taken.add(i)
        if mine:
            secciones.append(Section(
                nombre=str(raw.get("nombre") or "").strip(),
                material=str(raw.get("material") or "").strip(),
                lineas=sorted(mine),
            ))
    if len(secciones) < 2:
        return None
    # Cada línea con texto tiene que estar en algún grupo: si la IA dejó una afuera, no se separa.
    sin_grupo = [i for i in range(n) if i not in taken]
    if sin_grupo:
        logger.warning("[brief-splitter] líneas sin grupo %s: no se separa", sin_grupo)
        return None
    _seguir_referencias(lines, secciones)
    secciones = [sec for sec in secciones if sec.lineas]
    if len(secciones) < 2:
        return None
    sp = Split(lineas=lines, chips=chips, comun=sorted(set(comun)), secciones=secciones)
    _repartir_encabezados(sp)
    _expandir_alternativas(sp)
    return sp


def _referencia() -> "re.Pattern | None":
    """«… igual que la cocina»: frase de referencia + «que/a/de» + un ambiente. Todo sale de la config.

    Usa `frases_referencia` (más estrecha que `frases_mismo_material`): «baños iguales en el mismo de la cocina» es otro
    ambiente con el material de la cocina, no una línea de la cocina."""
    frases, pal = _alternativa(_lista_config("frases_referencia")), _alternativa(_sinonimos_ambiente())
    if not frases or not pal:
        return None
    return re.compile(
        rf"(?i)(?<!\w)(?:{frases})(?!\w).{{0,25}}?\b(?:que|a|de)\s+(?:el\s+|la\s+|los\s+|las\s+)?(?:de\s+(?:la\s+)?)?({pal})"
    )


def _referido(linea: str) -> str | None:
    """Clave del ambiente al que apunta «mismo material que la cocina», o None si el renglón no referencia a ninguno."""
    from app.modules.quote_engine.context_requirements import ambientes_en_linea

    rx = _referencia()
    m = rx.search(linea or "") if rx else None
    hall = ambientes_en_linea(m.group(1)) if m else []
    return hall[0][0] if hall else None


def _cabecera_de(clave: str, indices: list[int], lines: list[str]) -> int | None:
    """Índice del renglón que encabeza ese ambiente: el que lo nombra primero; si no, el primero que lo nombra."""
    from app.modules.quote_engine.context_requirements import ambientes_en_linea

    nombrados = {i: [c for c, _p in ambientes_en_linea(lines[i])] for i in indices}
    return next((i for i in indices if nombrados[i][:1] == [clave]), None) or \
        next((i for i in indices if clave in nombrados[i]), None)


def _seguir_referencias(lines: list[str], secciones: list["Section"]) -> None:
    """«isla … en el mismo material que la cocina»: la línea va en la sección de la cocina, no en una aparte.

    La IA a veces la deja sola; si la línea referida está en otra sección, se mueve (sin tocar el texto)."""
    for sec in list(secciones):
        for i in list(sec.lineas):
            ref = _referido(lines[i])
            if ref is None:
                continue
            destino = next(
                (o for o in secciones if o is not sec and _cabecera_de(ref, o.lineas, lines) is not None), None
            )
            if destino is not None:
                sec.lineas.remove(i)
                destino.lineas.append(i)
                destino.lineas.sort()


def _expandir_alternativas(sp: "Split") -> None:
    """«isla en neolith cement o en silestone dusk (cotizar las 2)» dentro de UNA sección: la sección se abre en una
    opción por material (la IA solo agrupa líneas y se quedaba con una de las dos)."""
    base = [sp.section_text(i) for i in range(len(sp.secciones))]
    nuevas: list[Section] = []
    textos: list[str] = []
    cambio = False
    for i, sec in enumerate(sp.secciones):
        texto = base[i]
        lineas = texto.split("\n")
        hallada = None
        for k, l in enumerate(lineas):
            if _CHIP.match(l):
                continue
            ch = _cadena_en_linea(l)
            if ch:
                hallada = (k, ch)
                break
        if not hallada:
            nuevas.append(sec)
            textos.append(texto)
            continue
        cambio = True
        k, (ini, fin, nombres) = hallada
        raiz = re.sub(r"(?i)\s*opci[oó]n\s*\d+\s*$", "", sec.nombre or "").strip()
        for n, nombre in enumerate(nombres, start=1):
            mat = _material_de_alternativa(lineas[k], ini, nombre)
            nl = list(lineas)
            nl[k] = _reemplazar_cadena(lineas[k], ini, fin, mat)
            textos.append("\n".join(nl))
            nuevas.append(Section(nombre=f"{raiz} opción {n}".strip(), material=mat, lineas=sec.lineas, alternativa=True))
    if cambio:
        sp.secciones, sp.textos = nuevas, textos


def _repartir_encabezados(sp: "Split") -> None:
    """«cocina y lavadero en silestone…, baños en mármol carrara:» nombra DOS materiales en un mismo renglón.

    La IA lo deja en una sola sección y la otra queda sin saber su material. Cada sección recibe de ese renglón
    solo el tramo que nombra SU material (corte en «,» o «;»), en su lugar original.
    """
    encabezados = [
        n for n, l in enumerate(sp.lineas)
        if n not in sp.chips and l.strip() and not re.search(r"\d", l) and len(material_mentions(l)) >= 2
        and any(n in sec.lineas for sec in sp.secciones)
    ]
    if not encabezados:
        return
    textos: list[str] = []
    for i, sec in enumerate(sp.secciones):
        propios = {m for m in material_mentions(sec.material)} or {sec.material.lower()}
        keep = set(sp.chips) | set(sp.comun) | set(sec.lineas)
        # el renglón de encabezado va solo en las secciones que nombra, y recortado a su tramo
        out: list[str] = []
        for n in sorted(keep | set(encabezados)):
            linea = sp.lineas[n]
            if n in encabezados:
                tramos = [t for t in re.split(r"[,;]\s*", linea) if t.strip()]
                mios = [t for t in tramos if material_mentions(t) & propios]
                if not mios:
                    continue
                linea = ", ".join(t.strip() for t in mios)
            out.append(linea)
            if n in sp.chips and n == max(sp.chips):
                out.append("")
        textos.append(re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip())
    sp.textos = textos


SPLIT_SYSTEM = """Sos un asistente de una marmolería. Recibís un pedido de presupuesto con las líneas NUMERADAS.
Tenés que agrupar las líneas, sin modificarlas, para armar UN presupuesto por MATERIAL.

Devolvé SOLO este JSON:
{"comun": [números de línea que valen para toda la obra: cliente, obra, localidad, flete, colocación, descuento, plazo, condiciones],
 "secciones": [{"nombre": "Cocina", "material": "Silestone Blanco Norte 20mm", "lineas": [números de línea de ese sector: el título, sus piezas y sus servicios]}]}

Reglas:
- UNA sección por material distinto. Si dos sectores usan el mismo material, van en la misma sección.
- Cada línea con texto va en exactamente UN grupo (comun o una sección). No repitas ni omitas líneas.
- Los servicios (pileta, anafe, tomas, regrueso, bacha) van en la sección del sector donde se piden.
- Un sector que dice «en el mismo material que la cocina» (o «igual que…») va en la MISMA sección que ese sector.
- Si el pedido tiene un solo material, devolvé una sola sección.
- Respondé únicamente el JSON, sin explicaciones."""


async def _call_llm(numbered: str) -> object:  # pragma: no cover - red
    import anthropic
    from app.core.config import settings

    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    resp = await client.messages.create(
        **params_de_llamada(settings.ANTHROPIC_MODEL, 2000),
        system=SPLIT_SYSTEM, messages=[{"role": "user", "content": numbered}],
    )
    await registrar_uso(None, settings.ANTHROPIC_MODEL, getattr(resp, "usage", None), "brief")
    text = texto_de(resp).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text[:-3] if text.endswith("```") else text
    return json.loads(text.strip())


def _ambiente_por_defecto() -> str:
    """Clave del ambiente cuando el brief no nombra ninguno (`contexto_por_ambiente.ambiente_por_defecto`)."""
    from app.modules.quote_engine.context_requirements import ambientes_config, contexto_por_ambiente_config

    cfg = ambientes_config()
    clave = str(contexto_por_ambiente_config().get("ambiente_por_defecto") or "").strip().lower()
    return clave if clave in cfg else next(iter(cfg))


def _ambiente_de_seccion(sp: "Split", sec: "Section") -> tuple[str, str]:
    """(clave base, palabra del brief) del ambiente de una sección: el primer renglón SUYO que nombra un ambiente; si no,
    el chip «Ambiente:»; si no, el ambiente por defecto de la config."""
    from app.modules.quote_engine.context_requirements import ambientes_en_linea

    for n in sorted(sec.lineas):
        hall = ambientes_en_linea(sp.lineas[n]) if 0 <= n < len(sp.lineas) else []
        if hall:
            return hall[0]
    for n in sp.chips:
        m = re.search(r"(?i)\bambiente:\s*([^·]*)", sp.lineas[n])
        hall = ambientes_en_linea(m.group(1)) if m else []
        if hall:
            return hall[0]
    return _ambiente_por_defecto(), ""


def asignar_ambientes(sp: "Split | None") -> "Split | None":
    """Ningún presupuesto nuevo sin `bd.ambiente`: a cada sección que no trae ambiente se le pone el suyo.

    Las secciones que comparten renglones (las opciones de un mismo ambiente: «cocina en A o B») comparten clave y se
    ordenan con `orden_material`; dos secciones con renglones distintos que caen en el mismo ambiente son «cocina» y
    «cocina-2». Las secciones que ya traen ambiente no se tocan. Función pura (modifica y devuelve el mismo Split)."""
    from app.modules.quote_engine.context_requirements import ambientes_config

    if sp is None:
        return None
    cfg = ambientes_config()
    usadas: dict[str, int] = {}
    orden = 0
    for sec in sp.secciones:
        if sec.ambiente_clave:
            m = re.search(r"-(\d+)$", sec.ambiente_clave)
            base = re.sub(r"-\d+$", "", sec.ambiente_clave)
            usadas[base] = max(usadas.get(base, 0), int(m.group(1)) if m else 1)
            orden = max(orden, int(sec.ambiente_orden or 0))
    por_lineas: dict[tuple, "Section"] = {}  # renglones → primera sección que los trae (sus opciones comparten ambiente)
    cuantos: dict[tuple, int] = {}
    for sec in sp.secciones:
        if sec.ambiente_clave:
            continue
        llave = tuple(sorted(sec.lineas))
        previa = por_lineas.get(llave) if llave else None
        if previa is not None:
            sec.ambiente_clave, sec.ambiente_etiqueta = previa.ambiente_clave, previa.ambiente_etiqueta
            sec.ambiente_orden, sec.ambiente_pieza = previa.ambiente_orden, previa.ambiente_pieza
            sec.orden_material = cuantos[llave]
            cuantos[llave] += 1
            continue
        base, palabra = _ambiente_de_seccion(sp, sec)
        n = usadas.get(base, 0) + 1
        usadas[base] = n
        etiqueta = (cfg.get(base) or {}).get("etiqueta") or base.title()
        orden += 1
        sec.ambiente_clave = base if n == 1 else f"{base}-{n}"
        sec.ambiente_etiqueta = etiqueta if n == 1 else f"{etiqueta} {n}"
        sec.ambiente_orden = orden
        sec.ambiente_pieza = palabra.strip().capitalize() if palabra else ""
        sec.orden_material = 0
        if llave:
            por_lineas[llave] = sec
            cuantos[llave] = 1
    return sp


def parece_pedido(text: str) -> bool:
    """El texto trae medidas o nombra un material: es un pedido, no una charla («hola», «cambiá el cliente»)."""
    return bool(_CON_MEDIDAS.search(text or "")) or bool(material_mentions(text or ""))


def split_unico(text: str) -> "Split | None":
    """Un pedido de un solo ambiente / un solo material (o que no se pudo partir con certeza): UNA sección con todo el
    brief, para que también tenga `bd.ambiente`. None si el texto no parece un pedido. Función pura."""
    if not parece_pedido(text):
        return None
    lines = number_lines(text)
    chips = chip_line_indexes(lines)
    cuerpo = [i for i, l in enumerate(lines) if i not in chips and l.strip()]
    if not cuerpo:
        return None
    menciones = {m for _i, _f, m in _menciones("\n".join(lines[i] for i in cuerpo))}
    material = next(iter(menciones)) if len(menciones) == 1 else ""
    sec = Section(nombre="", material=material, lineas=cuerpo)
    sp = Split(lineas=lines, chips=chips, comun=[], secciones=[sec], textos=[(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()])
    asignar_ambientes(sp)
    sec.nombre = sec.ambiente_etiqueta
    return sp


async def split_brief(text: str, llm=_call_llm) -> Split | None:
    """Separa el brief por material, o None si es de un solo material / no se pudo separar con seguridad.

    Con la pantalla por ambiente activa, cada sección sale con su ambiente (`asignar_ambientes`)."""
    from app.modules.quote_engine.context_requirements import vista_por_ambientes_activa

    sp = await _split_brief(text, llm)
    return asignar_ambientes(sp) if vista_por_ambientes_activa() else sp


async def _split_brief(text: str, llm) -> Split | None:
    """Separa el brief por material, o None si es de un solo material / no se pudo separar con seguridad."""
    if not might_have_several_materials(text) and not any(_cantidad_de_opciones(l)[0] >= 2 for l in number_lines(text)):
        return None
    alt = alternativas_split(text) or alternativas_por_linea(text)
    if alt is not None:
        return alt
    lines = number_lines(text)
    numbered = "\n".join(f"{i}: {l}" for i, l in enumerate(lines))
    try:
        data = await llm(numbered)
    except Exception as e:  # noqa: BLE001
        logger.warning("[brief-splitter] la IA no pudo agrupar: %s", e)
        return None
    return build_split(lines, data)


async def split_pedido(text: str, llm=_call_llm) -> Split | None:
    """El reparto de un pedido nuevo: por material/ambiente si se puede, y si no UNA sección con todo el brief.

    Con la pantalla por ambiente activa (la llave de la config) un pedido nuevo nunca queda sin ambiente: un solo
    material, la IA que falla o un renglón que no se puede partir con certeza dan un solo ambiente con lo que haya.
    None si la llave está apagada y no hay nada que separar, o si el texto no parece un pedido."""
    from app.modules.quote_engine.context_requirements import vista_por_ambientes_activa

    # Se anota qué contestó el modelo: si contestó un reparto que no cierra (o JSON roto), `RepartoInvalido` sube hasta el
    # agente, que pide una aclaración: `split_unico` cotizaría todos los renglones (el baño también) con el material de la
    # primera sección. Si el modelo no contestó (red, tope), sigue como antes: un solo ambiente.
    visto: dict = {}

    async def _llm_anotado(numbered: str) -> object:
        try:
            visto["data"] = await llm(numbered)
        except ValueError as e:  # JSONDecodeError: contestó algo ilegible
            visto["ilegible"] = str(e)
            raise
        return visto["data"]

    sp = await split_brief(text, _llm_anotado)
    if sp is None and vista_por_ambientes_activa():
        if "ilegible" in visto or ("data" in visto and reparto_invalido(number_lines(text), visto["data"])):
            logger.warning("[brief-splitter] el reparto de la IA no sirve: %r", visto)
            raise RepartoInvalido("reparto que no cierra")
        sp = split_unico(text)
    return sp
