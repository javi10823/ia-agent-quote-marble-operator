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

logger = logging.getLogger(__name__)

_CHIP = re.compile(r"(?i)^\s*(cliente|ambiente|plazo):\s*\S")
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
    """Materiales distintos nombrados en el texto (aprox.): barato, solo decide si vale la pena llamar a la IA."""
    keys: set[str] = set()
    for m in _MATERIAL_WORD.finditer(text or ""):
        words = [m.group(1).lower().replace(" ", "")]
        for w in m.group(2).split():
            w = w.lower().strip(".,;:()")
            if w in _STOP or not w.isalpha():
                break
            words.append(w)
        keys.add(" ".join(words[:3]))
    return keys


def might_have_several_materials(text: str) -> bool:
    keys = material_mentions(text)
    # «granito» solo no cuenta como un material distinto de «granito gris mara».
    concretos = {k for k in keys if len(k.split()) > 1 or k.split()[0] not in {"granito", "marmol", "mármol", "cuarzo"}}
    return len(concretos) >= 2


_FAMILIAS = {"silestone", "dekton", "neolith", "puraprima", "purastone", "laminatto", "granito", "marmol", "mármol", "cuarzo"}
_CONECTOR = re.compile(r"^\s*(?:,|/|\+|\by\b|\be\b|\bo\b)?\s*(?:(?:en|con)\s+)?$", re.IGNORECASE)


def _menciones(text: str) -> list[tuple[int, int, str]]:
    """(inicio, fin, nombre) de cada material nombrado, con sus palabras de apellido (Blanco Norte, Carrara).

    El apellido se lee a mano después de la familia: con una sola regex, «negro brasil o silestone blanco norte»
    se comía el «silestone» como apellido del anterior y la mención se perdía.
    """
    out: list[tuple[int, int, str]] = []
    pos = 0
    for m in _MATERIAL_WORD_SOLA.finditer(text):
        if m.start(1) < pos:
            continue
        words = [m.group(1)]
        end = m.end(1)
        while len(words) < 4:
            w = _SIGUIENTE.match(text, end)
            if not w:
                break
            token = w.group(1)
            if token.lower() in _STOP or not token.isalpha() or _MATERIAL_WORD_SOLA.fullmatch(token):
                break
            words.append(token)
            end = w.end()
        pos = end
        out.append((m.start(1), end, " ".join(words).title()))
    familia = ""
    arreglado: list[tuple[int, int, str]] = []
    for ini, fin, nombre in out:
        primera = nombre.split()[0].lower()
        if primera in _FAMILIAS:
            familia = nombre.split()[0]
        elif primera in {"negro", "gris"}:
            # «negro brasil», «gris mara», «negro absoluto» son GRANITOS, vengan después de lo que vengan
            # (después de «silestone» salía «Silestone Negro Brasil», que no existe).
            nombre = f"Granito {nombre}"
        arreglado.append((ini, fin, nombre))
    return arreglado


def alternativas_split(text: str) -> "Split | None":
    """El brief nombra DOS materiales para las mismas piezas («mesada de 1,20 x 0,60 en silestone y en mármol»).

    No hay líneas que repartir: cada material lleva TODAS las piezas. Solo aplica si las menciones forman
    una cadena unida por conectores («y», «e», «o», «,», «/», «en») sin medidas ni otras palabras en el medio;
    si los materiales aparecen en lugares distintos del texto, es el caso de siempre (la IA separa por líneas).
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
    # «en silestone blanco norte y en marmol carrara»: se saca el «en» que precede a la primera mención
    prefijo = re.sub(r"(?i)\b(?:en|con)\s+$", "", body[:ini])
    textos: list[str] = []
    for n in nombres:
        cuerpo = (prefijo + ("en " if prefijo.rstrip() != body[:ini].rstrip() else "") + n + body[fin:]).strip()
        pre = "\n".join(lines[i] for i in chips)
        textos.append((pre + "\n\n" if pre else "") + cuerpo)
    return Split(
        lineas=lines, chips=chips, comun=[],
        secciones=[Section(nombre="", material=n, lineas=body_idx) for n in nombres],
        textos=textos,
    )


@dataclass
class Section:
    nombre: str
    material: str
    lineas: list[int]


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
    """Líneas del brief. Un párrafo largo con varios materiales se parte en «;» y «. » para poder repartirlo:
    sin esto, un brief escrito de corrido (un solo renglón) nunca se separaba y un sector se perdía."""
    out: list[str] = []
    for l in (text or "").split("\n"):
        if len(l) > 120 and len(material_mentions(l)) >= 2 and not _CHIP.match(l):
            partes = [x for x in re.split(r"(?<=;)\s+|(?<=[a-z0-9]{4}\.)\s+", l, flags=re.IGNORECASE) if x.strip()]
            out.extend(partes or [l])
        else:
            out.append(l)
    return out


def chip_line_indexes(lines: list[str]) -> list[int]:
    """La primera línea «Cliente: X · Ambiente: Y · Plazo: Z» seguida de una línea en blanco."""
    if len(lines) >= 2 and lines[1].strip() == "":
        segs = [s.strip() for s in lines[0].split(" · ")]
        if segs and all(_CHIP.match(s) for s in segs):
            return [0]
    return []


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
    sp = Split(lineas=lines, chips=chips, comun=sorted(set(comun)), secciones=secciones)
    _repartir_encabezados(sp)
    return sp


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
- Si el pedido tiene un solo material, devolvé una sola sección.
- Respondé únicamente el JSON, sin explicaciones."""


async def _call_llm(numbered: str) -> object:  # pragma: no cover - red
    import anthropic
    from app.core.config import settings

    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    resp = await client.messages.create(
        model=settings.ANTHROPIC_MODEL, max_tokens=2000, temperature=0,
        system=SPLIT_SYSTEM, messages=[{"role": "user", "content": numbered}],
    )
    text = resp.content[0].text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text[:-3] if text.endswith("```") else text
    return json.loads(text.strip())


async def split_brief(text: str, llm=_call_llm) -> Split | None:
    """Separa el brief por material, o None si es de un solo material / no se pudo separar con seguridad."""
    if not might_have_several_materials(text):
        return None
    alt = alternativas_split(text)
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
