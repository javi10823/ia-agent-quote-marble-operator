"""Multi-crop solo con cotas del text layer; planos escaneados van por lectura visual."""
from app.modules.agent.agent import should_use_multi_crop


def test_con_cotas_y_flag_usa_multicrop():
    assert should_use_multi_crop(True, [object()]) is True


def test_plano_sin_texto_no_usa_multicrop():
    assert should_use_multi_crop(True, []) is False
    assert should_use_multi_crop(True, None) is False


def test_flag_apagado_nunca_usa_multicrop():
    assert should_use_multi_crop(False, [object()]) is False
