"""Anonimizador de casos de la IA (PURO: sin base, sin disco, sin red).

Reemplaza en todos los textos de un caso (brief, descripciones de piezas, correcciones, notas...):

    nombre del cliente   -> [CLIENTE]      nombre de la obra / proyecto -> [OBRA]
    arquitectos/estudios -> [ARQ]          (los de `catalog/architects.json`)
    teléfonos            -> [TEL]          mails -> [MAIL]
    «Av. Pellegrini 1234» -> [DIRECCION]

Las medidas NO se tocan («1500 x 620», «3,05 x 0,62», «285cm», «2.40 m»). El id público de un caso es
HMAC-SHA256(SECRET_KEY, quote_id)[:12]: estable entre exports y no reversible. El `quote_id` nunca sale.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CLIENTE, OBRA, ARQ, TEL, MAIL, DIRECCION, ID = "[CLIENTE]", "[OBRA]", "[ARQ]", "[TEL]", "[MAIL]", "[DIRECCION]", "[ID]"

# Palabras que no son un apellido aunque estén dentro de un nombre de cliente («Mármol SA»): no se reemplazan sueltas.
_PALABRAS_COMUNES = {"marmol", "granito", "silestone", "dekton", "casa", "obra", "estudio", "arquitectura",
                     "construcciones", "cocina", "bano", "baño", "departamento", "edificio", "torre", "sociedad"}

_MAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TEL_CAND_RE = re.compile(r"(?<![\w.,])\+?\d[\d\s().-]{5,}\d(?![\w])")
_DIR_RE = re.compile(
    r"(?<!\w)(?:calle|avenida|avda\.?|av\.?|bv\.?|bvd\.?|boulevard|blvd\.?|pasaje|pje\.?)\s+"
    r"(?=[^\W\d_])(?:[\w.°ºáéíóúñÁÉÍÓÚÑ]+\s+){0,3}?\d{1,5}(?![\w])",
    re.IGNORECASE,
)


def _es_telefono(candidato: str) -> bool:
    """¿Este tramo de dígitos y separadores es un teléfono y no una lista de medidas o una cifra con miles?"""
    s = candidato.strip()
    digitos = re.sub(r"\D", "", s)
    if not 8 <= len(digitos) <= 13:
        return False
    con_mas = s.startswith("+")
    grupos = [g for g in re.split(r"[^\d]+", s.lstrip("+")) if g]
    if len(grupos) == 1:
        return True  # corrido: 3415551234
    if con_mas:
        if grupos and grupos[0] == "54":
            grupos = grupos[1:]
        if grupos and grupos[0] == "9" and len(grupos) > 1:
            grupos = grupos[1:]
    if not grupos:
        return False
    if grupos[0] == "0" and len(grupos) > 1:
        grupos = grupos[1:]
    if len(grupos[0]) < 2 or any(len(g) < 3 for g in grupos[1:]):
        return False  # «1.20 0.60 2.40»: grupos cortos = medidas
    seps = set(re.findall(r"[^\d]+", s.lstrip("+")))
    if not con_mas and "(" not in s:
        # Miles con punto («12.500.000»): no es teléfono.
        if seps == {"."} and all(len(g) == 3 for g in grupos[1:]):
            return False
        # Solo espacios: «2400 1500 620» son medidas; se acepta solo la partición típica de un teléfono.
        if seps == {" "} and tuple(len(g) for g in grupos) not in {(3, 3, 4), (2, 4, 4), (3, 4, 4), (4, 4)}:
            return False
        if seps == {" "} and len(grupos) == 2:
            return False
    return True


def _reemplazar_telefonos(texto: str) -> str:
    return _TEL_CAND_RE.sub(lambda m: TEL if _es_telefono(m.group(0)) else m.group(0), texto)


def id_anonimo(quote_id: str, secreto: str) -> str:
    """HMAC-SHA256(secreto, quote_id)[:12]: estable y no reversible."""
    return hmac.new(secreto.encode(), str(quote_id).encode(), hashlib.sha256).hexdigest()[:12]


def nombres_de_arquitectos(ruta: Path | None = None) -> list[str]:
    """Nombres, estudios y tokens de `catalog/architects.json` (≥4 caracteres)."""
    ruta = ruta or Path(__file__).resolve().parents[3] / "catalog" / "architects.json"
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: set[str] = set()
    for a in datos if isinstance(datos, list) else []:
        if not isinstance(a, dict):
            continue
        for v in [a.get("name"), a.get("firm"), *(a.get("match_tokens") or [])]:
            if isinstance(v, str) and len(v.strip()) >= 4:
                out.add(v.strip())
    return sorted(out)


@dataclass
class Contexto:
    """Lo que hay que borrar de los textos de UN caso."""
    clientes: list[str] = field(default_factory=list)
    obras: list[str] = field(default_factory=list)
    arquitectos: list[str] = field(default_factory=list)
    literales: list[str] = field(default_factory=list)   # teléfono/mail crudos del cliente, quote_id
    quote_id: str | None = None


def contexto_de(cliente: dict | None, quote_id: str | None, arquitectos: list[str] | None = None) -> Contexto:
    cliente = cliente or {}
    nombre = (cliente.get("nombre") or "").strip()
    clientes = [nombre] if len(nombre) >= 3 else []
    palabras = [p for p in re.split(r"\s+", nombre) if len(p) >= 4 and p.casefold() not in _PALABRAS_COMUNES]
    if len(nombre.split()) >= 2:
        clientes += palabras
    proyecto = (cliente.get("proyecto") or "").strip()
    literales = [str(cliente[k]).strip() for k in ("telefono", "email") if cliente.get(k) and len(str(cliente[k]).strip()) >= 5]
    return Contexto(clientes=clientes, obras=[proyecto] if len(proyecto) >= 3 else [],
                    arquitectos=list(arquitectos or []), literales=literales, quote_id=quote_id)


def _sub_nombres(texto: str, nombres: list[str], marcador: str) -> str:
    for n in sorted(set(nombres), key=len, reverse=True):
        texto = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", marcador, texto, flags=re.IGNORECASE)
    return texto


def anonimizar_texto(texto: str, ctx: Contexto) -> str:
    if not texto:
        return texto
    if ctx.quote_id and len(ctx.quote_id) >= 8:
        texto = texto.replace(ctx.quote_id, ID)
    for lit in sorted(set(ctx.literales), key=len, reverse=True):
        texto = texto.replace(lit, MAIL if "@" in lit else TEL)
    texto = _sub_nombres(texto, ctx.arquitectos, ARQ)
    texto = _sub_nombres(texto, ctx.clientes, CLIENTE)
    texto = _sub_nombres(texto, ctx.obras, OBRA)
    texto = _MAIL_RE.sub(MAIL, texto)
    texto = _DIR_RE.sub(DIRECCION, texto)
    texto = _reemplazar_telefonos(texto)
    return texto


def anonimizar_valor(valor: Any, ctx: Contexto) -> Any:
    """Recorre dicts/listas y anonimiza todos los strings (los números no se tocan)."""
    if isinstance(valor, str):
        return anonimizar_texto(valor, ctx)
    if isinstance(valor, list):
        return [anonimizar_valor(v, ctx) for v in valor]
    if isinstance(valor, dict):
        return {k: anonimizar_valor(v, ctx) for k, v in valor.items()}
    return valor


CLIENTE_ANONIMO = {"nombre": CLIENTE, "telefono": TEL, "email": MAIL, "localidad": DIRECCION, "proyecto": OBRA}

# Campos de `archivos` que no salen: la ruta lleva el quote_id y el id de Drive identifica el archivo del cliente.
_ARCHIVO_PRIVADO = ("ruta", "drive_file_id", "nombre")


def extension_de(nombre: Any) -> str | None:
    ext = Path(str(nombre or "")).suffix.lower().lstrip(".")
    return ext if ext in ("pdf", "jpg", "jpeg", "png") else None


def anonimizar_datos(datos: dict, quote_id: str, arquitectos: list[str] | None = None) -> dict:
    """Devuelve una copia de `datos` (el JSON de un CasoIA) sin datos del cliente. No toca el original."""
    ctx = contexto_de(datos.get("cliente"), quote_id, arquitectos)
    out: dict[str, Any] = {}
    for k, v in datos.items():
        if k in ("cliente", "archivos"):
            continue
        out[k] = anonimizar_valor(v, ctx)
    out["cliente"] = dict(CLIENTE_ANONIMO)
    archivos = []
    for a in datos.get("archivos") or []:
        if not isinstance(a, dict):
            continue
        limpio = {k: anonimizar_valor(v, ctx) for k, v in a.items() if k not in _ARCHIVO_PRIVADO}
        limpio["ext"] = extension_de(a.get("nombre"))
        archivos.append(limpio)
    out["archivos"] = archivos
    return out
