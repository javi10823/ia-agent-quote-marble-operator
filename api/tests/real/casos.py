"""Conjunto fijo de casos para el modelo real. Las MISMAS funciones corren en dos modos:
- real (correr.py): el modelo de verdad, con la guardia de gasto;
- cassette (test_casos_con_cassette.py): el modelo doblado por tests/golden, red cerrada.

Reglas: las expectativas están escritas a mano (números y rótulos del calculador), son independientes de lo que genera el
sistema y SOLO miran datos estructurados (/pedido, /pieces, rótulos de /calculation, el breakdown releído). Nunca se
compara texto libre del modelo. Briefs anonimizados: solo «Cliente/Constructora/Casa Prueba», sin teléfonos ni mails.
No importa `app` al cargarse (el entorno del runner se pisa antes de importar nada de la app).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from tests.golden.esperados import caso1 as E1
from tests.golden.esperados import caso2 as E2
from tests.golden.esperados import caso4 as E4
from tests.golden.esperados import caso5 as E5

RESPUESTA_FIJA = "Seguí con lo confirmado"     # única respuesta que el «operador» da si el agente pregunta en vez de calcular
TOL = 0.006


def _F():
    from tests.golden import flujo

    return flujo


# ── infraestructura de chequeos ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Chequeo:
    id: str
    descripcion: str
    esperado: object
    observado: object
    ok: bool
    critico: bool = True


class CasoCortado(Exception):
    """Un paso previo falló y los siguientes no tienen sentido: el caso termina con lo medido hasta acá."""


def _igual(esperado, observado) -> bool:
    if isinstance(esperado, bool) or isinstance(observado, bool) or esperado is None or observado is None:
        return esperado is observado if (esperado is None or observado is None) else esperado == observado
    if isinstance(esperado, (int, float)) and isinstance(observado, (int, float)):
        return abs(esperado - observado) <= TOL
    if isinstance(esperado, (list, tuple)) and isinstance(observado, (list, tuple)):
        return len(esperado) == len(observado) and all(_igual(a, b) for a, b in zip(esperado, observado))
    if isinstance(esperado, dict) and isinstance(observado, dict):
        return esperado.keys() == observado.keys() and all(_igual(esperado[k], observado[k]) for k in esperado)
    return esperado == observado


class Ctx:
    def __init__(self, client, db_engine, monkeypatch, modo: str = "real") -> None:
        self.client, self.db_engine, self.monkeypatch, self.modo = client, db_engine, monkeypatch, modo
        self.chequeos: list[Chequeo] = []
        self.compartido: dict = {}
        self.paso = ""

    def chk(self, id: str, desc: str, esperado, observado, *, critico: bool = True, ok: bool | None = None) -> bool:
        ok = _igual(esperado, observado) if ok is None else ok
        self.chequeos.append(Chequeo(id, desc, esperado, observado, bool(ok), critico))
        return bool(ok)

    def exigir(self, ok: bool, motivo: str) -> None:
        if not ok:
            raise CasoCortado(motivo)

    @property
    def fallas_criticas(self) -> list[Chequeo]:
        return [c for c in self.chequeos if c.critico and not c.ok]


def _num(texto: str) -> int:
    return int(str(texto).replace("$", "").replace(".", "").split(",")[0])


def _qty(calc, texto: str):
    x = _F().linea(calc, texto) if calc else None
    return None if x is None else x.get("qty")


async def _calc(ctx: Ctx, qid: str):
    r = await ctx.client.get(f"/api/quotes/{qid}/calculation")
    if r.status_code != 200:
        return None
    j = r.json()
    return j if j.get("lines") else None


async def _calcular(ctx: Ctx, ids: list[str], p: str) -> dict:
    """Confirma lo leído y deja que el agente calcule. Si en vez de calcular pregunta, se anota como falla MENOR y el
    operador contesta una sola vez RESPUESTA_FIJA."""
    F = _F()
    ctx.paso = "calcular"
    await F.calcular(ctx.client, ids)
    for qid in ids:
        sin_calculo = await _calc(ctx, qid) is None
        ctx.chk(f"{p}.sin_pregunta", "el agente calcula sin preguntar", True, not sin_calculo, critico=False)
        if sin_calculo:
            await F.chat(ctx.client, qid, RESPUESTA_FIJA)
    return {qid: await _calc(ctx, qid) for qid in ids}


async def _releer(ctx: Ctx, qid: str):
    from tests.pedido_fixtures import releer

    return await releer(ctx.db_engine, qid)


async def _bd(ctx: Ctx, qid: str) -> dict:
    return (await _releer(ctx, qid)).quote_breakdown or {}


def _materiales(ped: dict) -> dict[str, str]:
    """{material: id del presupuesto}"""
    return {p["material"]: p["id"] for e in ped["ambientes"] for p in e["presupuestos"]}


def _encimeras(piezas: list[tuple]) -> list[list[float]]:
    return sorted([l, d] for t, _r, l, d in piezas if t == "encimera")


# ── C1 (#5 reparto multi-material) ───────────────────────────────────────────────────────────────────────────

RESP_COCINA = {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "Regrueso"}
RESP_ISLA = {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}
RESP_BANO = {"pileta": "De apoyo", "zocalo": "No lleva"}
PASO2_C1 = [{"clave": "cocina", "respuestas": RESP_COCINA}, {"clave": "isla", "respuestas": RESP_ISLA},
            {"clave": "bano", "respuestas": RESP_BANO}]
PASO2_SIN_BORDE = [{"clave": "cocina", "respuestas": {**RESP_COCINA, "borde": "No lleva"}}, *PASO2_C1[1:]]
SILESTONE, NEGRO = "Silestone Blanco Norte", "Granito Negro Brasil"


async def _armar_c1(ctx: Ctx, p: str, chequear: bool = True) -> dict:
    F = _F()

    def chk(*a, **k):
        return ctx.chk(*a, **k) if chequear else True

    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, E1.BRIEF)
    ped = await F.pedido(ctx.client, raiz)
    claves = sorted(e["clave"] for e in ped["ambientes"])
    chk(f"{p}.ambientes", "ambientes ⊇ cocina, isla, baño", ["bano", "cocina", "isla"], claves,
        ok={"bano", "cocina", "isla"} <= set(claves))
    mats = _materiales(ped)
    chk(f"{p}.materiales", "materiales de los presupuestos", sorted([NEGRO, SILESTONE]), sorted(mats))
    ctx.exigir(set(mats) == {SILESTONE, NEGRO}, "no hay un presupuesto por material")
    qa, qb = mats[SILESTONE], mats[NEGRO]
    ctx.paso = "paso2"
    r = await F.confirmar_paso2(ctx.client, raiz, PASO2_C1)
    chk(f"{p}.paso2", "confirmar el Paso 2 devuelve 200", 200, r.status_code)
    ctx.exigir(r.status_code == 200, "el Paso 2 no se confirmó")
    orden = [x["id"] for x in r.json()["presupuestos"]]
    await F.confirmar_contexto(ctx.client, orden)
    antes = {qid: await F.piezas(ctx.client, qid) for qid in (qa, qb)}
    chk(f"{p}.medidas_a", "medidas de las encimeras de Silestone (m)", [[2.0, 1.0], [2.6, 0.6]], _encimeras(antes[qa]))
    chk(f"{p}.medidas_b", "medidas de las encimeras de Negro Brasil (m)", [[1.2, 0.5]], _encimeras(antes[qb]))
    return {"raiz": raiz, "qa": qa, "qb": qb, "orden": orden, "antes": antes}


async def caso_c1(ctx: Ctx) -> None:
    F = _F()
    s = await _armar_c1(ctx, "C1")
    qa, qb = s["qa"], s["qb"]
    calcs = await _calcular(ctx, s["orden"], "C1")
    a, b = calcs.get(qa), calcs.get(qb)
    ctx.compartido["C1"] = {**s, "calcs": calcs}
    ctx.exigir(a is not None, "no hay cálculo del presupuesto de Silestone")
    ctx.paso = "chequeos"
    ctx.chk("C1.silestone_m2", "m² de Silestone (1,56+2,00+0,13+0,13)", 3.82, _qty(a, "SILESTONE"))
    ctx.chk("C1.colocacion", "colocación de A = m² total", 3.82, _qty(a, "Colocación"))
    ctx.chk("C1.pileta", "pegado de pileta de A", 1, _qty(a, "pegado pileta"))
    ctx.chk("C1.anafe", "anafe de A", 1, _qty(a, "anafe"))
    ctx.chk("C1.regrueso", "ml de regrueso de A", 2.6, _qty(a, "regrueso"))
    ctx.chk("C1.flete_a", "el flete de la obra se cobra en A", True, F.linea(a, "Flete") is not None)
    if b is not None:
        ctx.chk("C1.flete_b", "el flete NO se repite en B", False, F.linea(b, "Flete") is not None)
        ctx.chk("C1.b_m2", "m² de Negro Brasil (sin merma)", 0.6, _qty(b, "GRANITO"))
    else:
        ctx.chk("C1.b_calculo", "hay cálculo del presupuesto de Negro Brasil", True, False)


# ── C7 (#7 anafe por PATCH sobre el cálculo de C1, sin llamadas al modelo) ───────────────────────────────────

PRESERVADAS = ("ambiente", "plazo", "delivery_days", "localidad", "project", "project_source", "servicios_por_ambiente", "client_name")


async def _foto(ctx: Ctx, qid: str) -> dict:
    q = await _releer(ctx, qid)
    return {"cols": [q.client_name, q.project, q.localidad, q.material],
            "bd": {k: (q.quote_breakdown or {}).get(k) for k in PRESERVADAS}}


async def caso_c7(ctx: Ctx) -> None:
    F = _F()
    base = ctx.compartido.get("C1")
    ctx.exigir(base is not None and base["calcs"].get(base["qa"]) is not None, "C7 necesita el cálculo de C1")
    qid, c0 = base["qa"], base["calcs"][base["qa"]]
    f0 = await _foto(ctx, qid)
    ctx.paso = "patch_sin_anafe"
    r = await ctx.client.patch(f"/api/quotes/{qid}/options", json={"anafe": False})
    ctx.chk("C7.patch", "PATCH anafe=false devuelve 200", 200, r.status_code)
    ctx.exigir(r.status_code == 200, "el PATCH falló")
    c1, f1 = await _calc(ctx, qid), await _foto(ctx, qid)
    ctx.exigir(c1 is not None, "sin cálculo tras el PATCH")
    ctx.chk("C7.sin_linea_anafe", "desaparece la línea de anafe", False, F.linea(c1, "anafe") is not None)
    for clave in ("SILESTONE", "Colocación", "pegado pileta", "regrueso"):
        for campo in ("qty", "unitPrice", "total"):
            ctx.chk(f"C7.igual.{clave}.{campo}", f"{clave}: {campo} no cambia", (F.linea(c0, clave) or {}).get(campo),
                    (F.linea(c1, clave) or {}).get(campo))
    baja = _num(c0["totals"]["ars"]["value"]) - _num(c1["totals"]["ars"]["value"])
    ctx.chk("C7.baja_total", "el total baja exactamente lo que valía el anafe", (F.linea(c0, "anafe") or {}).get("total"), baja)
    ctx.chk("C7.datos", "ambiente, plazo, localidad y obra intactos", f0, f1)
    ctx.paso = "patch_con_anafe"
    r = await ctx.client.patch(f"/api/quotes/{qid}/options", json={"anafe": True})
    ctx.chk("C7.patch2", "PATCH anafe=true devuelve 200", 200, r.status_code)
    c2, f2 = await _calc(ctx, qid), await _foto(ctx, qid)
    ctx.exigir(c2 is not None, "sin cálculo al volver el anafe")
    ctx.chk("C7.total_vuelta", "vuelve el mismo total del primer cálculo", c0["totals"], c2["totals"])
    ctx.chk("C7.lineas_vuelta", "vuelven las mismas líneas", [(x["label"], x["qty"], x["total"]) for x in c0["lines"]],
            [(x["label"], x["qty"], x["total"]) for x in c2["lines"]])
    ctx.chk("C7.datos_vuelta", "los datos del pedido siguen intactos", f0, f2)


# ── C2 (#1 medida inventada) ─────────────────────────────────────────────────────────────────────────────────

async def caso_c2(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, E2.BRIEF)
    ped = await F.pedido(ctx.client, raiz)
    amb = {e["clave"]: e for e in ped["ambientes"]}
    ctx.chk("C2.ambientes", "hay cocina y baño", ["bano", "cocina"], sorted(amb), ok={"bano", "cocina"} <= set(amb))
    ctx.exigir("bano" in amb, "no hay baño")
    con_medida = [x for x in amb["bano"]["piezas"] if x.get("largo_m") is not None or x.get("ancho_m") is not None]
    ctx.chk("C2.bano_sin_medida", "ninguna pieza del baño tiene medida (el brief no la da)", 0, len(con_medida))
    ctx.paso = "confirmar"
    r = await F.confirmar_paso2(ctx.client, raiz, E2.PASO2, E2.DATOS)
    detalle = r.json().get("detail") if r.status_code == 422 else None
    codigo = detalle.get("code") if isinstance(detalle, dict) else None
    ctx.chk("C2.confirmar_422", "confirmar sin la medida del baño devuelve 422 pedido_incompleto", [422, "pedido_incompleto"],
            [r.status_code, codigo])
    con_total = []
    for qid in F.letras(ped).values():
        q = await _releer(ctx, qid)
        if q.total_ars or q.total_usd or "total_ars" in (q.quote_breakdown or {}):
            con_total.append(1)
    ctx.chk("C2.sin_importe", "ningún presupuesto tiene importe", 0, len(con_total))


# ── C3 (#2 borde reconfirmado) ───────────────────────────────────────────────────────────────────────────────

async def caso_c3(ctx: Ctx) -> None:
    F = _F()
    s = await _armar_c1(ctx, "C3", chequear=False)
    qa = s["qa"]
    calcs = await _calcular(ctx, s["orden"], "C3a")
    ctx.chk("C3.punto_de_partida", "antes de reconfirmar hay regrueso de 2,6 ml", 2.6, _qty(calcs.get(qa), "regrueso"))
    ctx.paso = "reconfirmar_sin_borde"
    r = await F.confirmar_paso2(ctx.client, s["raiz"], PASO2_SIN_BORDE)
    ctx.chk("C3.paso2", "reconfirmar sin borde devuelve 200", 200, r.status_code)
    ctx.exigir(r.status_code == 200, "no se pudo reconfirmar")
    bd = await _bd(ctx, qa)
    piezas = await F.piezas(ctx.client, qa)
    ctx.chk("C3.despiece", "el despiece ya no tiene regrueso", 0, len([x for x in piezas if x[0] == "regrueso"]))
    ctx.chk("C3.bd_regrueso", "breakdown: regrueso false y sin regrueso_ml", [False, False], [bd.get("regrueso"), "regrueso_ml" in bd],
            ok=bd.get("regrueso") is False and "regrueso_ml" not in bd)
    await F.confirmar_contexto(ctx.client, [qa])
    calcs = await _calcular(ctx, [qa], "C3b")
    a1 = calcs.get(qa)
    ctx.exigir(a1 is not None, "no hay cálculo tras reconfirmar")
    ctx.chk("C3.sin_linea_regrueso", "ninguna línea de regrueso", False, F.linea(a1, "regrueso") is not None)
    ctx.chk("C3.silestone_m2", "m² de Silestone sin regrueso (1,56+2,00+0,13)", 3.69, _qty(a1, "SILESTONE"))
    ctx.chk("C3.colocacion", "colocación sobre el total sin regrueso", 3.69, _qty(a1, "Colocación"))
    bd = await _bd(ctx, qa)
    ctx.chk("C3.bd_final", "breakdown final: regrueso false, sin ml", [False, False], [bd.get("regrueso"), bool(bd.get("regrueso_ml"))])


# ── C4 (#3 obra y localidad) ─────────────────────────────────────────────────────────────────────────────────

async def _obras(ctx: Ctx, raiz: str):
    F = _F()
    ped = await F.pedido(ctx.client, raiz)
    obras = []
    for qid in F.letras(ped).values():
        q = await _releer(ctx, qid)
        obras.append((q.project or "", q.localidad or ""))
    return ped, sorted(obras)


def _obra_con_material(obras) -> bool:
    return any(w in (o or "").lower() for o, _l in obras for w in ("silestone", "granito", "cocina", "baño"))


async def caso_c4(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "4a"
    raiz = await F.crear_con_brief(ctx.client, E4.BRIEF_CHIP_AMBIENTE)
    ped, obras = await _obras(ctx, raiz)
    ctx.chk("C4a.obra", "con el chip «Ambiente: cocina» la obra es «{cliente} - {localidad}»", [("Cliente Prueba - Rosario", "Rosario")] * 2,
            obras)
    ctx.chk("C4a.no_material", "la obra no contiene el material ni el ambiente", False, _obra_con_material(obras))
    ctx.paso = "4b"
    raiz = await F.crear_con_brief(ctx.client, E4.BRIEF_SIN_LOCALIDAD)
    ped, obras = await _obras(ctx, raiz)
    ctx.chk("C4b.por_defecto", "sin localidad va la de Configuración", [("Cliente Prueba - Rosario", "Rosario")] * 2, obras)
    ctx.chk("C4b.marcada", "la localidad figura como puesta por defecto", True, ped["datos"].get("localidad_por_defecto"))
    r = await ctx.client.patch(f"/api/quotes/{raiz}/pedido", json={"datos": {"localidad": "Funes"}})
    ctx.chk("C4b.patch", "cargar la localidad devuelve 200", 200, r.status_code)
    _ped, obras = await _obras(ctx, raiz)
    ctx.chk("C4b.obra_funes", "con la localidad cargada la obra pasa a «{cliente} - Funes»", [("Cliente Prueba - Funes", "Funes")] * 2, obras)
    ctx.paso = "4c"
    raiz = await F.crear_con_brief(ctx.client, E4.BRIEF_CON_OBRA)
    ped, obras = await _obras(ctx, raiz)
    ctx.chk("C4c.obra_explicita", "la obra escrita por el operador se mantiene", [("Casa Prueba", "Rosario")] * 2, obras)


# ── C5 (#4 edificio ×12) ─────────────────────────────────────────────────────────────────────────────────────

async def _tramo_unico(ctx: Ctx, qid: str):
    bd = await _bd(ctx, qid)
    tramos = [t for s in (bd.get("dual_read_result") or {}).get("sectores", []) for t in s.get("tramos", [])]
    return bd, tramos


async def caso_c5(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, E5.BRIEF)
    ped = await F.pedido(ctx.client, raiz)
    ids = list(F.letras(ped).values())
    ctx.exigir(len(ids) == 1, "se esperaba un solo presupuesto")
    qid = ids[0]
    r = await F.confirmar_paso2(ctx.client, raiz, E5.PASO2)
    ctx.chk("C5.paso2", "confirmar el Paso 2 devuelve 200", 200, r.status_code)
    ctx.exigir(r.status_code == 200, "el Paso 2 no se confirmó")
    await F.confirmar_contexto(ctx.client, [qid])
    calcs = await _calcular(ctx, [qid], "C5")
    bd, tramos = await _tramo_unico(ctx, qid)
    ctx.chk("C5.un_tramo", "un solo tramo leído", 1, len(tramos))
    ctx.exigir(len(tramos) == 1, "no hay un tramo único")
    t = tramos[0]
    ctx.chk("C5.cantidad", "12 mesadas = quantity 12", 12, t.get("quantity"))
    ctx.chk("C5.medidas", "1,50 x 0,60", [1.5, 0.6], [(t.get("largo_m") or {}).get("valor"), (t.get("ancho_m") or {}).get("valor")])
    ctx.chk("C5.m2_tramo", "m² del tramo (12 x 0,90)", 10.8, (t.get("m2") or {}).get("valor"))
    a = calcs.get(qid)
    ctx.exigir(a is not None, "no hay cálculo")
    ctx.chk("C5.granito_m2", "m² de granito", 10.8, _qty(a, "GRANITO"))
    ctx.chk("C5.pileta", "12 pegados de pileta", 12, _qty(a, "pegado pileta"))
    ctx.chk("C5.anafe", "12 anafes", 12, _qty(a, "anafe"))


# ── C6 (#6 plazo del operador), B1–B3 (banco anonimizado): SIN cassette, se confirman con la primera corrida paga ──

BRIEF_C6 = ("Cliente: Cliente Prueba\nentrega en 4 semanas, obra en Funes: cocina 2,60 x 0,60 en granito gris mara "
            "y baño 1,20 x 0,50 en silestone blanco norte")

BRIEF_B1 = ("Cliente: Cliente Prueba · Ambiente: Cocina · Plazo: 30 dias\n\n"
            "la obra es en Funes, casa de Cliente Prueba\n"
            "cotizar mesada de cocina en silestone blanco norte y en granito negro brasil\n"
            "- tramo 1: 2,40 x 0,62\n- tramo 2: 1.2x.6\n- isla 180x90 cm con 2 patas laterales de 0,90 alto\n"
            "zocalo de 5cm en los tramos contra la pared\n"
            "pileta johnson simple en el tramo 1, anafe 4 hornallas en tramo 2\ncon colocacion")

BRIEF_B2 = ("Cliente: Cliente Prueba · Ambiente: Cocina y baño · Plazo: 30 dias\n\n"
            "cocina en silestone blanco zeus mesada 2,20 x1 metro?? o 2,20 x 0,62 confirmar, otra de 1,5 , zocalo 3.4, "
            "alzada 2,2 alto 60?\n"
            "baño purastone statuario mesada 0.8 x .5 y otra 80 x 50 (son 2 iguales o la misma?)\nrosario")

BRIEF_B3 = ("Cliente: Cliente Prueba · Ambiente: Cocina con isla · Plazo: 45 dias\n\n"
            "Obra: Casa Prueba\n"
            "cocina perimetral en purastone blanco paloma:\n  - mesada 2,80 x 0,60\n  - mesada 1,95 x 0,60\n"
            "  - alzada entre alacenas 2,80 x 0,55\n  - pileta empotrada johnson doble, anafe\n"
            "isla en dekton laurent 12mm:\n  - tapa 2,20 x1 metro\n  - 2 patas de 1,00 x 0,90 (alto)\n"
            "  - faldon perimetral de 10 cm\nsin zocalos en ninguna pieza\nflete y colocacion")


async def caso_c6(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, BRIEF_C6)
    ped = await F.pedido(ctx.client, raiz)
    ctx.chk("C6.plazo", "el plazo escrito por el operador contiene «4 semanas»", True, "4 semanas" in str(ped["datos"].get("plazo") or "").lower())
    ctx.chk("C6.localidad_raiz", "localidad Funes en el pedido", "Funes", ped["datos"].get("localidad"))
    ids = list(F.letras(ped).values())
    ctx.exigir(bool(ids), "no hay presupuestos")
    ctx.paso = "releer"
    locs, plazos = [], []
    for qid in ids:
        q = await _releer(ctx, qid)
        locs.append(q.localidad)
        plazos.append("4 semanas" in str((q.quote_breakdown or {}).get("plazo") or "").lower())
    ctx.chk("C6.localidad_hermanos", "Funes en todos los presupuestos al releer", ["Funes"] * len(ids), locs)
    ctx.chk("C6.plazo_hermanos", "el plazo se conserva en todos los presupuestos al releer", [True] * len(ids), plazos)


RESPUESTAS_POR_SERVICIO = {"pileta": "Empotrada", "zocalo": "Sí, 5 cm", "anafe": "Sí", "borde": "No lleva"}
RESPUESTAS_ISLA = {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}


def paso2_desde_dudas(ped: dict, por_ambiente: dict | None = None) -> list[dict]:
    """Paso 2 del operador a partir de las dudas que muestra la propia pantalla: la respuesta sale de las tablas de arriba."""
    por_ambiente = {"isla": RESPUESTAS_ISLA, **(por_ambiente or {})}
    out = []
    for e in ped["ambientes"]:
        base = por_ambiente.get(e["clave"], RESPUESTAS_POR_SERVICIO)
        resp = {d["servicio"]: base[d["servicio"]] for d in e.get("dudas", []) if base.get(d["servicio"]) in d.get("opciones", [])}
        out.append({"clave": e["clave"], "respuestas": resp})
    return out


async def caso_b1(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, BRIEF_B1)
    ped = await F.pedido(ctx.client, raiz)
    mats = _materiales(ped)
    ctx.chk("B1.materiales", "dos presupuestos: Silestone y Negro Brasil", sorted([NEGRO, SILESTONE]), sorted(mats))
    ctx.chk("B1.localidad", "localidad Funes", "Funes", ped["datos"].get("localidad"))
    ctx.exigir(set(mats) == {SILESTONE, NEGRO}, "no hay un presupuesto por material")
    ctx.paso = "paso2"
    r = await F.confirmar_paso2(ctx.client, raiz, paso2_desde_dudas(ped))
    ctx.chk("B1.paso2", "confirmar el Paso 2 devuelve 200", 200, r.status_code)
    ctx.exigir(r.status_code == 200, "el Paso 2 no se confirmó")
    orden = [x["id"] for x in r.json()["presupuestos"]]
    await F.confirmar_contexto(ctx.client, orden)
    piezas = {m: _encimeras(await F.piezas(ctx.client, qid)) for m, qid in mats.items()}
    ctx.chk("B1.mismas_piezas", "los dos presupuestos tienen las mismas piezas", piezas[SILESTONE], piezas[NEGRO])
    for m, enc in piezas.items():
        ctx.chk(f"B1.tramo2.{m}", "«1.2x.6» queda 1,20 x 0,60", True, [1.2, 0.6] in enc, ok=any(_igual([1.2, 0.6], x) for x in enc))
        ctx.chk(f"B1.isla.{m}", "isla «180x90 cm» queda 1,80 x 0,90", True, [1.8, 0.9] in enc, ok=any(_igual([1.8, 0.9], x) for x in enc))
    calcs = await _calcular(ctx, orden, "B1")
    for m, qid in mats.items():
        ctx.chk(f"B1.anafe.{m}", "una sola línea de anafe", 1, _qty(calcs.get(qid), "anafe"))


async def caso_b2(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, BRIEF_B2)
    ped = await F.pedido(ctx.client, raiz)
    piezas = [x for e in ped["ambientes"] for x in e["piezas"]]
    sin_ancho = [x for x in piezas if x.get("largo_m") is not None and _igual(1.5, x["largo_m"]) and x.get("ancho_m") is None]
    ctx.chk("B2.otra_de_1_5", "«otra de 1,5» queda sin ancho", 1, len(sin_ancho))
    ctx.paso = "confirmar"
    r = await F.confirmar_paso2(ctx.client, raiz, paso2_desde_dudas(ped))
    ctx.chk("B2.confirmar_422", "confirmar con una medida ambigua devuelve 422", 422, r.status_code)
    con_total = 0
    for qid in F.letras(ped).values():
        q = await _releer(ctx, qid)
        con_total += 1 if (q.total_ars or q.total_usd) else 0
    ctx.chk("B2.sin_importe", "ningún presupuesto tiene importe", 0, con_total)


async def caso_b3(ctx: Ctx) -> None:
    F = _F()
    F.zona_con_flete(ctx.monkeypatch)
    ctx.paso = "brief"
    raiz = await F.crear_con_brief(ctx.client, BRIEF_B3)
    ped = await F.pedido(ctx.client, raiz)
    ids = list(F.letras(ped).values())
    ctx.exigir(bool(ids), "no hay presupuestos")
    patas, zocalos = [], 0
    for qid in ids:
        r = await ctx.client.get(f"/api/quotes/{qid}/pieces")
        ctx.exigir(r.status_code == 200, "no se pudo leer el despiece")
        ps = r.json()["pieces"]
        patas.append(sum(int(x.get("quantity") or 1) for x in ps if _igual(1000, x["width_mm"] / 1.0) and _igual(900, x["depth_mm"] / 1.0)))
        zocalos += sum(1 for x in ps if x["type"] == "zocalo")
    ctx.chk("B3.patas", "2 patas de 1,00 x 0,90 en el presupuesto de la isla", 2, max(patas))
    ctx.chk("B3.sin_zocalos", "sin zócalos en ninguna pieza", 0, zocalos)


# ── catálogo de casos ────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Caso:
    id: str
    titulo: str
    bug: str
    llamadas: tuple          # (split, parser, Haiku, agente) esperadas
    usd: float               # estimado (se confirma en la primera corrida paga)
    correr: object
    cassettes: tuple | None  # claves de tests/golden/casos para correrlo con cassette (None = sin cassette)
    sobre: str | None = None
    nota: str = ""
    extra: dict = field(default_factory=dict)


CASOS: list[Caso] = [
    Caso("C1", "Reparto multi-material: cocina e isla en Silestone, baño en Negro Brasil", "#5", (1, 2, 2, 2), 0.22, caso_c1, ("lectura1", "caso1")),
    Caso("C2", "Medida inventada: el baño no se mide", "#1", (0, 1, 1, 0), 0.01, caso_c2, ("caso2",)),
    Caso("C3", "Borde reconfirmado: el regrueso viejo no se cobra", "#2", (1, 2, 2, 3), 0.25, caso_c3, ("lectura1", "caso1", "caso3a")),
    Caso("C4", "Obra y localidad: nunca el material", "#3", (3, 6, 6, 0), 0.06, caso_c4, ("lectura4a", "lectura4b", "lectura4c")),
    Caso("C5", "Edificio: 12 mesadas, 12 piletas, 12 anafes", "#4", (0, 1, 1, 1), 0.17, caso_c5, ("caso5a",)),
    Caso("C6", "Plazo del operador y localidad Funes", "#6", (1, 2, 2, 0), 0.02, caso_c6, None, nota="sin cassette"),
    Caso("C7", "Anafe por PATCH sobre C1: recalcula sin pisar el pedido", "#7", (0, 0, 0, 0), 0.0, caso_c7, ("lectura1", "caso1"), sobre="C1"),
    Caso("B1", "Banco 1 (anonimizado): dos materiales, 1.2x.6, isla en cm", "banco", (1, 4, 2, 2), 0.25, caso_b1, None, nota="sin cassette"),
    Caso("B2", "Banco 5 (anonimizado): medida ambigua", "banco", (1, 2, 2, 0), 0.02, caso_b2, None, nota="sin cassette"),
    Caso("B3", "Banco 3 (anonimizado): patas de isla, sin zócalos", "banco", (1, 2, 2, 0), 0.02, caso_b3, None, nota="sin cassette"),
]
POR_ID = {c.id: c for c in CASOS}


async def ejecutar(caso: Caso, ctx: Ctx) -> list[Chequeo]:
    """Corre un caso y devuelve SUS chequeos. Nada se propaga: una excepción es un chequeo crítico fallido (solo el tipo,
    nunca el mensaje, que podría traer texto del modelo)."""
    desde = len(ctx.chequeos)
    ctx.paso = ""
    try:
        await caso.correr(ctx)
    except CasoCortado as e:
        ctx.chk(f"{caso.id}.cortado", f"el caso se cortó: {e}", "completo", "cortado", ok=False)
    except Exception as e:  # noqa: BLE001
        ctx.chk(f"{caso.id}.excepcion", f"excepción en el paso «{ctx.paso}»", None, type(e).__name__, ok=False)
    return ctx.chequeos[desde:]
