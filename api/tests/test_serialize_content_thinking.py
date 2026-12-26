from types import SimpleNamespace
from app.modules.agent.agent import _serialize_content


class _B(SimpleNamespace):
    def model_dump(self):
        return dict(self.__dict__)


def test_pensamiento_vacio_se_descarta():
    out = _serialize_content([_B(type="thinking", thinking="", signature="s"), _B(type="text", text="hola")])
    assert out == [{"type": "text", "text": "hola"}]


def test_pensamiento_con_texto_conserva_solo_campos_validos():
    out = _serialize_content([_B(type="thinking", thinking="algo", signature="s", text=None)])
    assert out == [{"type": "thinking", "thinking": "algo", "signature": "s"}]
