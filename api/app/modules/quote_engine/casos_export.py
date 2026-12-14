"""Export anonimizado de los casos de la IA: un ZIP en streaming con `casos.jsonl`, `LEEME.txt` y (opcional) los planos.

Nunca sale el quote_id (el id público es un HMAC), ni el cliente, ni el nombre del archivo del plano.
"""
from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import AsyncIterator

from sqlalchemy import select

from app.core.config import settings
from app.models.caso_ia import CasoIA
from app.modules.quote_engine import anonimizar
from app.modules.quote_engine.caso_ia import VERSION_ESQUEMA
from app.modules.quote_engine.casos_ia import _output_dir

logger = logging.getLogger(__name__)

LEEME = """Casos de la IA - export anonimizado
Generado: {fecha}
Versión del esquema: {version}

USO INTERNO: los PDF de planos pueden traer nombre y dirección en la carátula. Solo se incluyen con planos=si.

Contenido
- casos.jsonl: un caso por línea. Campos: id (HMAC de 12 caracteres, estable entre exports, no reversible),
  version_esquema, estado ("verificado" o "parcial"), creado, datos.
- planos/<id>/<sha256>.<ext>: solo con planos=si. JPG/PNG re-codificados sin metadatos (EXIF); el sha256 del
  nombre es el del archivo ORIGINAL (por eso puede no coincidir con el contenido de las imágenes). PDF sin cambios.

datos (versión 1): brief, lectura_ia, despiece_confirmado, despiece_final, correcciones, precision, calculo,
archivos [{{sha256, bytes, mime, copiado, ext}}], modelos, version_app, costo, tiempos, alertas_vigia,
cliente (siempre con marcadores), origen_pedido.

Marcadores: [CLIENTE] [OBRA] [ARQ] [TEL] [MAIL] [DIRECCION] [ID]. Las medidas no se tocan.
"""


class _Salida(io.RawIOBase):
    """Destino de zipfile que junta bytes para ir entregándolos (zipfile solo necesita write/tell/flush)."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.pos = 0

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:  # type: ignore[override]
        self.buf += b
        self.pos += len(b)
        return len(b)

    def tell(self) -> int:
        return self.pos

    def flush(self) -> None:
        pass

    def tomar(self) -> bytes:
        d = bytes(self.buf)
        self.buf.clear()
        return d


def sin_metadatos(contenido: bytes, ext: str) -> bytes | None:
    """JPG/PNG re-codificados sin EXIF (con la rotación ya aplicada). None si no se pudo leer."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(contenido)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if "A" in im.mode or "transparency" in im.info else "RGB")
            limpia = Image.frombytes(im.mode, im.size, im.tobytes())  # píxeles solos: sin EXIF, ICC ni texto
            out = io.BytesIO()
            if ext in ("jpg", "jpeg"):
                limpia.convert("RGB").save(out, format="JPEG", quality=95)
            else:
                limpia.save(out, format="PNG")
            return out.getvalue()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[casos_export] no se pudo limpiar una imagen: {type(e).__name__}")
        return None


def _leer_plano(archivo: dict) -> bytes | None:
    ruta = archivo.get("ruta")
    if not archivo.get("copiado") or not ruta:
        return None
    base = (_output_dir() / "_casos").resolve()
    p = (_output_dir() / ruta).resolve()
    if base not in p.parents or not p.is_file():
        return None
    try:
        return p.read_bytes()
    except OSError:
        return None


def rango_de_fechas(desde: str | None, hasta: str | None) -> tuple[datetime | None, datetime | None]:
    """«YYYY-MM-DD»; `hasta` es inclusivo. Lanza ValueError si el formato es malo."""
    d = datetime.combine(date.fromisoformat(desde), datetime.min.time(), tzinfo=timezone.utc) if desde else None
    h = (datetime.combine(date.fromisoformat(hasta), datetime.min.time(), tzinfo=timezone.utc) + timedelta(days=1)) if hasta else None
    return d, h


def linea_de_caso(caso: CasoIA, arquitectos: list[str]) -> tuple[dict, str]:
    id_anon = anonimizar.id_anonimo(caso.quote_id, settings.SECRET_KEY)
    registro = {
        "id": id_anon,
        "version_esquema": caso.version_esquema,
        "estado": caso.estado,
        "creado": caso.creado.isoformat() if caso.creado else None,
        "datos": anonimizar.anonimizar_datos(caso.datos or {}, caso.quote_id, arquitectos),
    }
    return registro, id_anon


async def generar_zip(desde: str | None, hasta: str | None, planos: bool) -> AsyncIterator[bytes]:
    from app.core import database

    d, h = rango_de_fechas(desde, hasta)
    arquitectos = anonimizar.nombres_de_arquitectos()
    salida = _Salida()
    zf = zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED)
    async with database.AsyncSessionLocal() as sesion:
        consulta = select(CasoIA).order_by(CasoIA.creado, CasoIA.quote_id)
        if d:
            consulta = consulta.where(CasoIA.creado >= d)
        if h:
            consulta = consulta.where(CasoIA.creado < h)
        casos = (await sesion.execute(consulta)).scalars().all()
    pendientes: list[tuple[str, dict]] = []
    with zf.open("casos.jsonl", "w", force_zip64=True) as f:
        for caso in casos:
            registro, id_anon = linea_de_caso(caso, arquitectos)
            f.write((json.dumps(registro, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
            if planos:
                pendientes += [(id_anon, a) for a in (caso.datos or {}).get("archivos") or [] if isinstance(a, dict)]
            chunk = salida.tomar()
            if chunk:
                yield chunk
    for id_anon, a in pendientes:
        ext = anonimizar.extension_de(a.get("nombre"))
        sha = str(a.get("sha256") or "")
        if not ext or not sha.isalnum():
            continue
        contenido = _leer_plano(a)
        if contenido is None:
            continue
        if ext != "pdf":
            contenido = sin_metadatos(contenido, ext)
            if contenido is None:
                continue
        zf.writestr(f"planos/{id_anon}/{sha}.{ext}", contenido)
        chunk = salida.tomar()
        if chunk:
            yield chunk
    zf.writestr("LEEME.txt", LEEME.format(fecha=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                                           version=VERSION_ESQUEMA))
    zf.close()
    chunk = salida.tomar()
    if chunk:
        yield chunk
