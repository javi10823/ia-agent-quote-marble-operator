"""Enderezado de planos sin texto (fotos/escaneos girados)."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from app.modules.quote_engine.plan_orientation import (
    ROTATIONS,
    exif_upright,
    rotate_jpeg,
    rotation_from_answer,
    upright,
)


def _jpeg(size=(40, 20), color=(200, 30, 30), exif_orientation: int | None = None) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    if exif_orientation:
        exif = img.getexif()
        exif[0x0112] = exif_orientation
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


class TestRotationFromAnswer:
    @pytest.mark.parametrize("key,deg", list(ROTATIONS.items()))
    def test_cada_opcion_da_sus_grados(self, key, deg):
        assert rotation_from_answer({"derecha": key, "seguro": True}) == deg

    def test_minuscula_y_espacios(self):
        assert rotation_from_answer({"derecha": " b ", "seguro": True}) == 90

    def test_sin_seguridad_no_gira(self):
        assert rotation_from_answer({"derecha": "C", "seguro": False}) == 0

    @pytest.mark.parametrize("bad", [None, {}, {"derecha": "Z", "seguro": True}, {"derecha": "B"}, "B", []])
    def test_respuesta_invalida_no_gira(self, bad):
        assert rotation_from_answer(bad) == 0


class TestRotateJpeg:
    def test_cero_grados_devuelve_los_mismos_bytes(self):
        data = _jpeg()
        assert rotate_jpeg(data, 0) is data

    def test_90_intercambia_ancho_y_alto(self):
        out = Image.open(io.BytesIO(rotate_jpeg(_jpeg((40, 20)), 90)))
        assert out.size == (20, 40)

    def test_180_conserva_el_tamano(self):
        out = Image.open(io.BytesIO(rotate_jpeg(_jpeg((40, 20)), 180)))
        assert out.size == (40, 20)


class TestExifUpright:
    def test_sin_exif_no_cambia(self):
        data = _jpeg()
        assert exif_upright(data) is data

    def test_exif_derecha_no_cambia(self):
        data = _jpeg(exif_orientation=1)
        assert exif_upright(data) is data

    def test_exif_girado_se_aplica(self):
        # Orientation 6 = hay que girar 90° para verla derecha: 40x20 pasa a 20x40.
        out = Image.open(io.BytesIO(exif_upright(_jpeg((40, 20), exif_orientation=6))))
        assert out.size == (20, 40)

    def test_bytes_que_no_son_imagen_se_devuelven_iguales(self):
        assert exif_upright(b"no soy una imagen") == b"no soy una imagen"


@pytest.mark.asyncio
class TestUpright:
    async def test_falla_del_modelo_devuelve_la_imagen_original(self, monkeypatch):
        import anthropic

        class Boom:
            def __init__(self, *a, **k):
                raise RuntimeError("sin red")

        monkeypatch.setattr(anthropic, "AsyncAnthropic", Boom)
        data = _jpeg()
        out, deg = await upright(data)
        assert out is data and deg == 0

    async def test_el_modelo_pide_girar_y_se_aplica(self, monkeypatch):
        import anthropic

        class _Block:
            text = '{"derecha": "B", "seguro": true}'

        class _Resp:
            content = [_Block()]

        class _Messages:
            async def create(self, **kwargs):
                # 4 imágenes (una por orientación) + el texto de la consigna.
                assert sum(1 for c in kwargs["messages"][0]["content"] if c["type"] == "image") == 4
                return _Resp()

        class Fake:
            def __init__(self, *a, **k):
                self.messages = _Messages()

        monkeypatch.setattr(anthropic, "AsyncAnthropic", Fake)
        out, deg = await upright(_jpeg((40, 20)))
        assert deg == 90
        assert Image.open(io.BytesIO(out)).size == (20, 40)

    async def test_modelo_inseguro_no_gira(self, monkeypatch):
        import anthropic

        class _Block:
            text = '{"derecha": "C", "seguro": false}'

        class _Messages:
            async def create(self, **kwargs):
                return type("R", (), {"content": [_Block()]})()

        class Fake:
            def __init__(self, *a, **k):
                self.messages = _Messages()

        monkeypatch.setattr(anthropic, "AsyncAnthropic", Fake)
        data = _jpeg()
        out, deg = await upright(data)
        assert out is data and deg == 0
