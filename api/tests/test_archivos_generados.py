"""Los PDF/Excel generados desde la pantalla se recuperan de Drive si el disco del servidor se borra."""
import uuid

import pytest
from sqlalchemy import select

from app.models.quote import Quote, QuoteStatus


async def _quote(db_session, **cols):
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="Estudio Prueba", project="P", material="Granito",
                         status=QuoteStatus.VALIDATED, quote_breakdown={"material_name": "GRANITO", "mo_items": [], "total_ars": 0, "total_usd": 100, "material_currency": "USD"}, **cols))
    await db_session.commit()
    return qid


@pytest.mark.asyncio
async def test_si_el_archivo_no_esta_en_disco_redirige_al_pdf_de_drive(client, db_session):
    qid = await _quote(db_session, pdf_url=None)
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    q.pdf_url = f"/files/{qid}/Presupuesto Prueba.pdf"
    q.excel_url = f"/files/{qid}/Presupuesto Prueba.xlsx"
    q.drive_pdf_url = "https://drive.google.com/file/d/PDF/view"
    q.drive_excel_url = "https://drive.google.com/file/d/XLS/view"
    await db_session.commit()
    r = await client.get(f"/files/{qid}/Presupuesto%20Prueba.pdf", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://drive.google.com/file/d/PDF/view"
    r = await client.get(f"/files/{qid}/Presupuesto%20Prueba.xlsx", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://drive.google.com/file/d/XLS/view"


@pytest.mark.asyncio
async def test_un_archivo_que_no_es_del_presupuesto_sigue_dando_404(client, db_session):
    qid = await _quote(db_session)
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    q.pdf_url = f"/files/{qid}/A.pdf"
    q.drive_pdf_url = "https://drive.google.com/file/d/PDF/view"
    await db_session.commit()
    assert (await client.get(f"/files/{qid}/otro.pdf", follow_redirects=False)).status_code == 404
    assert (await client.get(f"/files/{qid}/A.xlsx", follow_redirects=False)).status_code == 404


@pytest.mark.asyncio
async def test_generate_sube_pdf_y_excel_por_separado_y_guarda_cada_enlace(client, db_session, monkeypatch, tmp_path):
    qid = await _quote(db_session)
    (tmp_path / qid).mkdir()
    (tmp_path / qid / "base.pdf").write_bytes(b"%PDF")
    (tmp_path / qid / "base.xlsx").write_bytes(b"xlsx")
    monkeypatch.setattr("app.core.static.OUTPUT_DIR", tmp_path)

    async def fake_generate(quote_id, data):
        return {"ok": True, "pdf_url": f"/files/{quote_id}/base.pdf", "excel_url": f"/files/{quote_id}/base.xlsx", "filename_base": "base"}

    subidos = []

    async def fake_upload(path, subfolder=""):
        subidos.append((path.rsplit("/", 1)[-1], subfolder))
        n = path.rsplit(".", 1)[-1]
        return {"ok": True, "file_id": f"id-{n}", "drive_url": f"https://drive.google.com/{n}"}

    monkeypatch.setattr("app.modules.agent.tools.document_tool.generate_documents", fake_generate)
    monkeypatch.setattr("app.modules.agent.tools.drive_tool.upload_single_file_to_drive", fake_upload)
    r = await client.post(f"/api/quotes/{qid}/generate")
    assert r.status_code == 200, r.text
    assert sorted(x[0] for x in subidos) == ["base.pdf", "base.xlsx"] and subidos[0][1] == "Estudio Prueba"
    # La respuesta trae el enlace del PDF (es el que se comparte con el cliente) y el del Excel.
    j = r.json()
    assert j["drive_pdf_url"] == "https://drive.google.com/pdf" and j["drive_excel_url"] == "https://drive.google.com/xlsx"
    q = (await db_session.execute(select(Quote).where(Quote.id == qid))).scalar_one()
    await db_session.refresh(q)
    assert q.drive_pdf_url == "https://drive.google.com/pdf" and q.drive_excel_url == "https://drive.google.com/xlsx"
    assert q.drive_url == "https://drive.google.com/pdf" and q.status == QuoteStatus.VALIDATED


@pytest.mark.asyncio
async def test_generate_no_genera_si_el_calculo_tiene_errores_de_validacion(client, db_session, monkeypatch):
    """Revisión Opus 01/12: el botón generaba aunque los m² no cerraran."""
    qid = str(uuid.uuid4())
    db_session.add(Quote(
        id=qid, client_name="Estudio Prueba", project="P", material="Granito", status=QuoteStatus.DRAFT,
        quote_breakdown={
            "material_name": "GRANITO", "mo_items": [], "material_m2": 5.0, "total_ars": 0, "total_usd": 100, "material_currency": "USD",
            "piece_details": [{"description": "Mesada", "largo": 2.0, "dim2": 0.6, "m2": 1.2, "quantity": 1}],
        },
    ))
    await db_session.commit()
    llamado = []

    async def fake_generate(quote_id, data):
        llamado.append(quote_id)
        return {"ok": True}

    monkeypatch.setattr("app.modules.agent.tools.document_tool.generate_documents", fake_generate)
    r = await client.post(f"/api/quotes/{qid}/generate")
    assert r.status_code == 422 and "no coincide con suma de piezas" in r.json()["detail"]
    assert llamado == []
