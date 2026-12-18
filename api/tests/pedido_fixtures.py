"""Pedidos de prueba para el Paso 2 por ambiente (GET/PATCH/DELETE/confirmar de `/pedido`)."""
from datetime import datetime, timedelta

from app.models.quote import Quote, QuoteStatus

T0 = datetime(2026, 12, 15, 10, 0, 0)


def tramo(desc, largo, ancho, tid="t1"):
    return {"id": tid, "descripcion": desc, "largo_m": {"valor": largo, "status": "CONFIRMADO"},
            "ancho_m": {"valor": ancho, "status": "CONFIRMADO"}, "m2": {"valor": round(largo * ancho, 2)},
            "quantity": 1, "zocalos": [], "frentin": [], "regrueso": []}


def sector(sid, tipo, etiqueta, tramos=None, sin_medida=None):
    return {"id": sid, "tipo": tipo, "etiqueta": etiqueta, "tramos": tramos or [],
            **({"piezas_sin_medida": sin_medida} if sin_medida else {}), "ambiguedades": []}


def quote(qid, grupo, orden, om, material, sectores, *, parent="raiz", cliente="Javi test", project="Javi test - Rosario",
          localidad="Rosario", minutos=0, elegir=False, extra_bd=None, etiqueta=None):
    base = grupo.split("-")[0]
    amb = {"clave": grupo, "etiqueta": etiqueta or {"bano": "Baño"}.get(base, base.title()), "orden": orden, "orden_material": om}
    if elegir:
        amb["elegir_material"] = True
    bd = {"ambiente": amb, "dual_read_result": {"source": "TEXT", "sectores": sectores},
          "project_source": "inferred", **(extra_bd or {})}
    return Quote(id=qid, client_name=cliente, project=project, material=material, localidad=localidad,
                 status=QuoteStatus.DRAFT, parent_quote_id=parent if qid != parent else None, quote_kind="obra_material",
                 created_at=T0 + timedelta(minutes=minutos), quote_breakdown=bd, messages=[])


def pedido_de_seis():
    """Cocina (2 materiales, con isla en el mismo presupuesto), baño sin medidas (2 opciones a elegir), segundo baño,
    lavadero y quincho: 6 ambientes en el riel, 6 presupuestos."""
    cocina = [sector("s1", "cocina", "Cocina", [tramo("Mesada cocina", 2.6, 0.6, "t1")]),
              sector("s2", "isla", "Isla", [tramo("Isla", 2.0, 1.0, "t2")])]
    return [
        quote("raiz", "cocina", 1, 0, "SILESTONE BLANCO NORTE 20MM", cocina),
        quote("c2", "cocina", 1, 1, "GRANITO BLANCO CEARA", cocina, minutos=1),
        quote("b1", "bano", 2, 0, "Mármol", [sector("s1", "bano", "Baño", sin_medida=["Vanitory"])], elegir=True, minutos=2),
        quote("b2", "bano", 2, 1, "Mármol", [sector("s1", "bano", "Baño", sin_medida=["Vanitory"])], elegir=True, minutos=3),
        quote("bb", "bano-2", 3, 0, "GRANITO NEGRO BRASIL", [sector("s1", "bano", "Baño", [tramo("Vanitory visitas", 1.2, 0.5)])],
              minutos=4, etiqueta="Baño 2"),
        quote("lv", "lavadero", 4, 0, "GRANITO GRIS MARA", [sector("s1", "lavadero", "Lavadero", [tramo("Mesada lavadero", 1.0, 0.6)])], minutos=5),
        quote("qn", "quincho", 5, 0, "GRANITO NEGRO BRASIL", [sector("s1", "quincho", "Quincho", [tramo("Mesada quincho", 2.0, 0.6)])], minutos=6),
    ]


async def guardar(db_session, quotes):
    for q in quotes:
        db_session.add(q)
    await db_session.commit()
    return quotes


async def releer(db_engine, qid):
    """Lee el presupuesto desde una sesión NUEVA (como si se hubiera cerrado y reabierto): lo que no se guardó no aparece."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    async with async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)() as sesion:
        return await sesion.get(Quote, qid)
