"""Cálculo real (calculate_quote) sobre el mundo congelado de tests/golden/entorno.py, sin modelo ni red.

Lo usan las pruebas de propiedades (test_invariantes_*.py, test_validadores_sinteticos.py)."""
from __future__ import annotations

import copy

import pytest

from tests.golden.entorno import congelar_mundo


@pytest.fixture
def mundo_congelado(monkeypatch):
    congelar_mundo(monkeypatch)


def entrada_base(**cambios) -> dict:
    """Cocina de Silestone con zócalo, pileta empotrada y anafe, en Rosario (todo sintético y a mano)."""
    base = {"client_name": "Cliente Prueba", "project": "Cliente Prueba - Rosario", "material": "SILESTONE BLANCO NORTE",
            "pieces": [{"description": "Mesada cocina", "largo": 2.6, "prof": 0.6},
                       {"description": "Zócalo trasero", "largo": 2.6, "alto": 0.05}],
            "localidad": "Rosario", "colocacion": True, "pileta": "empotrada_cliente", "pileta_qty": 1, "anafe": True,
            "plazo": "30 días"}
    base.update(cambios)
    return copy.deepcopy(base)


def calcular(entrada: dict) -> dict:
    from app.modules.quote_engine.calculator import calculate_quote

    return calculate_quote(copy.deepcopy(entrada))
