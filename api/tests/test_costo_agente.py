from app.modules.agent.agent import _con_cache_en_historial, _costo_usd_vuelta


def test_marca_el_ultimo_bloque_sin_tocar_el_original():
    msgs = [{"role": "user", "content": "hola"},
            {"role": "assistant", "content": [{"type": "text", "text": "a"}, {"type": "tool_use", "id": "1", "name": "x", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": "ok"}]}]
    out = _con_cache_en_historial(msgs)
    assert out[-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in msgs[-1]["content"][-1]
    assert sum(1 for m in out for b in (m["content"] if isinstance(m["content"], list) else []) if "cache_control" in b) == 1


def test_mensaje_de_texto_plano_pasa_a_bloque_con_marca():
    out = _con_cache_en_historial([{"role": "user", "content": "hola"}])
    assert out[0]["content"] == [{"type": "text", "text": "hola", "cache_control": {"type": "ephemeral"}}]


def test_casos_borde_no_rompen():
    assert _con_cache_en_historial([]) == []
    vacio = [{"role": "user", "content": ""}]
    assert _con_cache_en_historial(vacio) == vacio


def test_costo_con_precios_reales_por_modelo():
    # 1M de entrada + 1M de salida
    assert round(_costo_usd_vuelta("claude-opus-4-6", 1_000_000, 1_000_000, 0, 0), 2) == 30.0
    assert round(_costo_usd_vuelta("claude-sonnet-4-6", 1_000_000, 1_000_000, 0, 0), 2) == 18.0
    # escritura de caché de Opus: 6,25 por millón
    assert round(_costo_usd_vuelta("claude-opus-4-6", 0, 0, 0, 1_000_000), 2) == 6.25
