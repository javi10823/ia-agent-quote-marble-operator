"""Pruebas metamórficas: la misma obra dicha de otra manera tiene que leerse igual. SOLO LECTURA (separador del brief,
parser de medidas y Haiku; sin agente): ~USD 0,02 por variante. Se compara por material, nunca por letra de presupuesto.

Las medidas esperadas están escritas a mano; nunca se compara texto libre del modelo."""
from __future__ import annotations

from tests.golden.esperados import caso1 as E1
from tests.golden.esperados import caso5 as E5
from tests.real.casos import Ctx, _F, _igual, _tramo_unico

CABECERA = "Cliente: Cliente Prueba · Plazo: 30 días\n"
BRIEF_BANO_PRIMERO = CABECERA + ("baño vanitory 1,20 x 0,50 en granito negro brasil y cocina 2,60 x 0,60 e isla 2 x 1 "
                                 "en silestone blanco norte, en rosario")
BRIEF_MATERIAL_PRIMERO = CABECERA + ("en silestone blanco norte: cocina 2,60 x 0,60 e isla 2 x 1; "
                                     "en granito negro brasil: vanitory 1,20 x 0,50, en rosario")
SEPARADORES = ("2,60 x 0,60", "2.60×0.60", "2,60X0,60")
UNIDADES = ("260 x 60 cm", "2600 x 600 mm")
BASE_BASE = "Cliente: Cliente Prueba · Plazo: 30 días\n"
VARIANTES_COSTO = 11     # lecturas: base, orden, 3 separadores, 2 unidades, material primero, ×1 y ×12 (para --seco)


def firma(ped: dict) -> list:
    """Multiconjunto de (ambiente, material, medidas ordenadas) del pedido. No mira letras ni textos."""
    out = []
    for e in ped["ambientes"]:
        medidas = sorted(([x.get("largo_m"), x.get("ancho_m")] for x in e["piezas"]), key=repr)
        for p in e["presupuestos"]:
            out.append([e["clave"], p["material"], medidas])
    return sorted(out, key=repr)


def medidas_de(ped: dict) -> list:
    return sorted(([x.get("largo_m"), x.get("ancho_m")] for e in ped["ambientes"] for x in e["piezas"]), key=repr)


async def _leer(ctx: Ctx, brief: str) -> dict:
    F = _F()
    raiz = await F.crear_con_brief(ctx.client, brief)
    ped = await F.pedido(ctx.client, raiz)
    return {"raiz": raiz, "ped": ped, "firma": firma(ped), "medidas": medidas_de(ped),
            "localidad": ped["datos"].get("localidad"), "plazo": ped["datos"].get("plazo")}


async def metamorficas(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)

    async def leer(id_: str, brief: str):
        ctx.paso = id_
        try:
            return await _leer(ctx, brief)
        except Exception as e:  # noqa: BLE001
            ctx.chk(f"{id_}.lectura", "el brief se pudo leer", True, type(e).__name__, ok=False)
            return None

    base = await leer("M0", E1.BRIEF)
    # (1) orden: baño primero y después cocina e isla
    v = await leer("M1", BRIEF_BANO_PRIMERO)
    if base and v:
        ctx.chk("M1.reparto", "mismo (ambiente, material, medidas) al reordenar", base["firma"], v["firma"])
        ctx.chk("M1.localidad_plazo", "misma localidad y mismo plazo", [base["localidad"], base["plazo"]], [v["localidad"], v["plazo"]])
    # (2) separadores
    firmas = []
    for i, m in enumerate(SEPARADORES):
        v = await leer(f"M2.{i}", f"{BASE_BASE}cocina {m} en silestone blanco norte, en rosario")
        if v:
            firmas.append(v["firma"])
            ctx.chk(f"M2.{i}.medidas", f"«{m}» se lee 2,60 x 0,60", [[2.6, 0.6]], v["medidas"])
    ctx.chk("M2.iguales", "los tres separadores dan la misma lectura", True, all(f == firmas[0] for f in firmas) and len(firmas) == 3)
    # (3) unidades: cm y mm = metros
    for i, m in enumerate(UNIDADES):
        v = await leer(f"M3.{i}", f"{BASE_BASE}cocina {m} en silestone blanco norte, en rosario")
        if v:
            ctx.chk(f"M3.{i}.medidas", f"«{m}» se lee 2,60 x 0,60 m", [[2.6, 0.6]], v["medidas"])
    # (4) material primero vs ambiente primero
    v = await leer("M4", BRIEF_MATERIAL_PRIMERO)
    if base and v:
        ctx.chk("M4.reparto", "mismo reparto con el material primero", base["firma"], v["firma"])
    # ×1 vs ×12: solo cambia la cantidad y la proporción exacta de m²
    uno = await leer("M5.1", E5.BRIEF_UNA)
    doce = await leer("M5.12", E5.BRIEF)
    if uno and doce:
        try:
            ctx.paso = "M5"
            _b1, t1 = await _tramo_unico(ctx, next(iter(F.letras(uno["ped"]).values())))
            _b12, t12 = await _tramo_unico(ctx, next(iter(F.letras(doce["ped"]).values())))
            ctx.chk("M5.cantidades", "quantity 1 vs 12", [1, 12], [t1[0].get("quantity"), t12[0].get("quantity")])
            ctx.chk("M5.m2_proporcional", "m² ×12 = 12 × m² ×1", True,
                    _igual(12 * t1[0]["m2"]["valor"], t12[0]["m2"]["valor"]))
            ctx.chk("M5.mismas_medidas", "las medidas por unidad no cambian", uno["medidas"], doce["medidas"])
        except Exception as e:  # noqa: BLE001
            ctx.chk("M5.lectura", "se pudo comparar ×1 con ×12", True, type(e).__name__, ok=False)
