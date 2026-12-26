"""La lista de presupuestos del pedido (Paso 2) necesita el nombre de cada uno: «Cocina + Isla opción 1»."""
from app.models.quote import Quote, QuoteStatus


async def test_compare_devuelve_el_nombre_de_cada_presupuesto(client, db_session):
    db_session.add_all([
        Quote(id="p1", client_name="Javi", project="Cocina + Isla opción 1", material="SILESTONE BLANCO NORTE",
              status=QuoteStatus.DRAFT, quote_breakdown={}),
        Quote(id="p2", client_name="Javi", project="Vanitory opción 1", material="MARMOL CARRARA EXTRA",
              status=QuoteStatus.DRAFT, quote_breakdown={}, parent_quote_id="p1", quote_kind="obra_material"),
    ])
    await db_session.commit()
    r = await client.get("/api/quotes/p2/compare")
    assert r.status_code == 200, r.text
    assert [q["project"] for q in r.json()["quotes"]] == ["Cocina + Isla opción 1", "Vanitory opción 1"]
