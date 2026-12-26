"""Reglas del taller sobre zócalos y alzadas (confirmadas el 11/12/2026, casos c03 y c11 del banco).

Van detrás de `ai_engine.taller_rules_mode`:
  off     → no hace nada (el comportamiento de siempre)
  shadow  → calcula qué cambiaría y lo registra como `[taller-sombra]`, sin cambiar el resultado
  enforce → lo aplica

1. Un tramo sin cota propia en su lado trasero, que arriba trae una alzada y un zócalo con su
   cota (ej. «130 ZOCALO» y «116 ALZADA»), mide la suma de las dos (1,30 + 1,16 = 2,46).
2. Donde va alzada no va zócalo: el zócalo de ese lado mide el largo del lado menos las alzadas.
"""
from __future__ import annotations

import logging

MODOS = ("off", "shadow", "enforce")

PROMPT_EXTRA = """

Regla del taller (lados sin cota propia): si un lado de una mesada no tiene cota en su propio eje pero arriba de ese lado están dibujados un zócalo y una alzada, cada uno con su cota escrita al lado (ej. "130 ZOCALO" y "116 ALZADA"), dejá el "largo" del tramo vacío [] y agregá los dos extras del lado "trasero" con su cota en "largo": el zócalo {"tipo": "zocalo", "largo": [1.30], "tramo": N, "lado": "trasero", "alto": 0.07} y la alzada {"tipo": "alzada", "largo": [1.16], "alto": 0.65, "tramo": N, "lado": "trasero"}. El sistema suma las dos cotas y arma el largo del tramo. Donde hay alzada no hay zócalo: no lo repitas sobre el mismo tramo de pared."""


def modo() -> str:
    try:
        from app.modules.agent.tools.catalog_tool import get_ai_config
        m = str(get_ai_config().get("taller_rules_mode", "off")).strip().lower()
    except Exception:  # noqa: BLE001 — sin config, apagado
        return "off"
    return m if m in MODOS else "off"


def _tramo_de(extra: dict) -> int:
    try:
        return int(extra.get("tramo"))
    except (TypeError, ValueError):
        return 1


def pata_por_suma(mesada: dict, aplicar: bool) -> list[str]:
    """Regla 1, sobre el JSON del modelo (antes de armar los tramos). Devuelve los avisos."""
    from app.modules.quote_engine.scanned_plan_pieces import clase_de_lado

    tramos = mesada.get("tramos") if isinstance(mesada.get("tramos"), list) else []
    extras = [e for e in (mesada.get("extras") or []) if isinstance(e, dict)]
    avisos: list[str] = []
    for i, t in enumerate(tramos, start=1):
        if not isinstance(t, dict) or t.get("largo"):
            continue
        partes: list[tuple[str, object]] = []
        for e in extras:
            tipo = str(e.get("tipo") or "").strip().lower().replace("ó", "o")
            largo = e.get("largo")
            if (_tramo_de(e) == i and tipo in ("zocalo", "alzada") and isinstance(largo, list) and len(largo) == 1
                    and clase_de_lado(str(e.get("lado") or "")) == "trasero"):
                partes.append((tipo, largo[0]))
        if {p[0] for p in partes} != {"zocalo", "alzada"} or len(partes) > 3:
            continue
        cotas = [p[1] for p in partes]
        avisos.append(f"tramo {i}: sin cota propia, el largo sale de sumar el zócalo y la alzada dibujados arriba ({cotas})")
        if aplicar:
            t["largo"] = cotas
            t.pop("menos", None)  # la suma ya incluye la esquina
    return avisos


def alzada_resta_zocalo(tramos: list[dict], aplicar: bool) -> list[str]:
    """Regla 2, sobre los tramos ya armados. Devuelve los avisos."""
    from app.modules.quote_engine.scanned_plan_pieces import _round2, clase_de_lado

    avisos: list[str] = []
    for tr in tramos:
        items = tr.get("zocalos") or []
        alzadas = [z for z in items if z.get("tipo") == "alzada"]
        for clase in ("trasero", "cabecera"):
            alz_ml = sum((a.get("ml") or 0) for a in alzadas if clase_de_lado(str(a.get("lado") or "")) == clase)
            zocs = [z for z in items if z.get("tipo", "zocalo") == "zocalo" and z.get("_clase") == clase]
            if not alz_ml or not zocs:
                continue
            z = zocs[0]
            nuevo = round((z.get("ml") or 0) - alz_ml, 3)
            if nuevo <= 0.005:
                avisos.append(f"{tr['descripcion']}: la alzada cubre todo el lado {clase}, no va zócalo")
                if aplicar:
                    items.remove(z)
                continue
            if nuevo < (z.get("ml") or 0):
                avisos.append(f"{tr['descripcion']}: zócalo {clase} de {z['ml']:.2f} a {nuevo:.2f} m (donde va alzada no va zócalo)")
                if aplicar:
                    z["ml"] = nuevo
                    z["m2"] = _round2(nuevo * (z.get("alto_m") or 0))
                    z["unanchored_reason"] = (z.get("unanchored_reason") or "") + (
                        f". Se restaron {alz_ml:.2f} m de alzada del mismo lado (regla del taller)")
    return avisos


def registrar(avisos: list[str], aplicado: bool) -> None:
    for a in avisos:
        logging.warning(f"[taller-{'regla' if aplicado else 'sombra'}] {a}")
