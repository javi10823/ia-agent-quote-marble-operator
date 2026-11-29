"""GET /files/... cae a Drive cuando el archivo local ya no existe (disco efímero).

Antes `_find_drive_url_in_files_v2` usaba `urllib` sin importarlo a nivel módulo:
el NameError se tragaba en un `except Exception` y TODOS los archivos viejos
(planos, PDF, Excel) daban 404 tras un redeploy.
"""
import uuid

import pytest


@pytest.mark.asyncio
async def test_archivo_faltante_redirige_a_drive(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    qid = str(uuid.uuid4())
    db_session.add(Quote(
        id=qid, client_name="T", project="P", material="M", status=QuoteStatus.DRAFT,
        source_files=[{
            "filename": "plano viejo.jpeg",
            "url": f"/files/{qid}/sources/plano viejo.jpeg",
            "drive_download_url": "https://drive.google.com/uc?id=abc&export=download",
        }],
    ))
    await db_session.commit()
    r = await client.get(f"/files/{qid}/sources/plano viejo.jpeg", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://drive.google.com/uc?id=abc&export=download"


@pytest.mark.asyncio
async def test_con_files_v2_y_plano_en_source_files_redirige_a_drive(client, db_session):
    """Caso real de produccion: el presupuesto tiene files_v2 (PDF/Excel generados)
    y el plano solo esta en source_files. Recorrer files_v2 usaba `urllib` sin
    importar y el NameError se tragaba: 404 para todo."""
    from app.models.quote import Quote, QuoteStatus
    qid = str(uuid.uuid4())
    db_session.add(Quote(
        id=qid, client_name="T", project="P", material="M", status=QuoteStatus.DRAFT,
        quote_breakdown={"files_v2": {"items": [
            {"filename": "presupuesto.pdf", "local_url": f"/files/{qid}/presupuesto.pdf"},
        ]}},
        source_files=[{
            "filename": "render.jpeg",
            "url": f"/files/{qid}/sources/render.jpeg",
            "drive_download_url": "https://drive.google.com/uc?id=xyz&export=download",
        }],
    ))
    await db_session.commit()
    r = await client.get(f"/files/{qid}/sources/render.jpeg", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"].endswith("id=xyz&export=download")


@pytest.mark.asyncio
async def test_archivo_inexistente_sigue_siendo_404(client):
    r = await client.get(f"/files/{uuid.uuid4()}/sources/nada.pdf", follow_redirects=False)
    assert r.status_code == 404
