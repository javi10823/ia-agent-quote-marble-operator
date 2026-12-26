"""De dónde salió cada medida guardada: la comparación de la que habla el plan, con filas ESCRITAS A MANO por caso.

Cada fila de `esperados/casoN.py` dice (letra, ambiente, pieza, dimensión, valor en m, fuente, fragmento literal,
línea del brief, palabras del ambiente). Se comprueba que:
 1. el valor guardado coincide con el de la fila;
 2. la marca guardada corresponde a la clase de fuente (texto / paso2:zocalo / paso2:borde / operador);
 3. el fragmento está en la línea del brief y justo detrás de la palabra de ESE ambiente (no del de al lado);
    las filas del Paso 2 (zócalo/borde) se comprueban contra la respuesta que dio el operador;
 4. no hay pieza guardada sin una fila que la explique.
"""
from __future__ import annotations

_AMBIENTES = ("cocina", "isla", "baño", "vanitory", "lavadero", "quincho")


def piezas_guardadas(bd: dict) -> list[tuple]:
    """(pieza, dimensión, valor, clase de fuente) leído de las marcas que la app guardó en el despiece."""
    out: list[tuple] = []
    for s in (bd.get("dual_read_result") or {}).get("sectores") or []:
        for t in s.get("tramos") or []:
            for dim, key in (("largo", "largo_m"), ("ancho", "ancho_m")):
                f = t.get(key) or {}
                if f.get("valor") is None:
                    continue
                if f.get("status") == "UNANCHORED":
                    clase = "defecto"
                elif t.get("_from_text"):
                    clase = "texto"
                elif t.get("_manual"):
                    clase = "operador"
                else:
                    clase = "desconocida"
                out.append((t.get("descripcion"), dim, f["valor"], clase))
            for lista, rotulo in (("zocalos", "Zócalo"), ("regrueso", "Regrueso"), ("frentin", "Frentín")):
                for z in t.get(lista) or []:
                    nombre = f'{rotulo} {z.get("lado")}'
                    clase = z.get("origen") or ("operador" if z.get("_manual") else ("defecto" if z.get("alto_por_defecto") else "texto"))
                    out.append((nombre, "ml", z.get("ml"), clase))
                    out.append((nombre, "alto", z.get("alto_m"), clase))
    return out


def _nombre_antes(linea: str, fragmento: str) -> str | None:
    """La palabra de ambiente más cercana ANTES del fragmento en esa línea."""
    i = linea.lower().find(fragmento.lower())
    if i < 0:
        return None
    previo = linea.lower()[:i]
    mejor, pos = None, -1
    for w in _AMBIENTES:
        j = previo.rfind(w)
        if j > pos:
            mejor, pos = w, j
    return mejor


def verificar(brief: str, filas: list[tuple], bds: dict[str, dict], paso2: dict[str, dict]) -> list[str]:
    """Devuelve la lista de errores (vacía si todo cuadra). `bds` es {letra: quote_breakdown}; `paso2` {ambiente: respuestas}."""
    errores: list[str] = []
    lineas = brief.splitlines()
    guardadas = {letra: piezas_guardadas(bd) for letra, bd in bds.items()}
    usadas: set[tuple] = set()
    for letra, amb, pieza, dim, valor, fuente, frag, nlinea, palabras in filas:
        halladas = [g for g in guardadas.get(letra, []) if g[0] == pieza and g[1] == dim]
        if not halladas:
            errores.append(f"{letra}/{pieza}/{dim}: la fila dice {valor} pero no hay nada guardado")
            continue
        _p, _d, v, clase = halladas[0]
        usadas.add((letra, pieza, dim))
        if v is None or abs(float(v) - valor) > 1e-9:
            errores.append(f"{letra}/{pieza}/{dim}: guardado {v}, esperado {valor}")
        if clase != fuente:
            errores.append(f"{letra}/{pieza}/{dim}: la marca guardada dice «{clase}», la fuente esperada es «{fuente}»")
        if fuente == "texto":
            linea = lineas[nlinea] if nlinea is not None and nlinea < len(lineas) else ""
            if frag not in linea:
                errores.append(f"{letra}/{pieza}: el fragmento «{frag}» no está en la línea {nlinea} del brief")
            elif _nombre_antes(linea, frag) not in palabras:
                errores.append(f"{letra}/{pieza}: «{frag}» está después de «{_nombre_antes(linea, frag)}», no de {palabras}")
        elif fuente.startswith("paso2:"):
            servicio = fuente.split(":", 1)[1]
            dicho = str((paso2.get(amb) or {}).get(servicio) or "")
            if frag != dicho:
                errores.append(f"{letra}/{pieza}: el operador contestó «{dicho}» en {servicio} de {amb}, la fila dice «{frag}»")
    for letra, lista in guardadas.items():
        for pieza, dim, v, clase in lista:
            if (letra, pieza, dim) not in usadas:
                errores.append(f"{letra}/{pieza}/{dim}={v} ({clase}): hay una medida guardada sin fila que la explique")
    return errores
