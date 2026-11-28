"""Motivo de las correcciones del operador al despiece."""
import uuid

import pytest

from app.modules.quote_engine.correction_feedback import (
    InvalidFeedback, REASONS, append_entry, build_entry, summarize,
)


def _entry(action="edit", reason="leyo_mal", **kw):
    return build_entry(action=action, reason=reason, piece_id="t1", **kw)


def test_motivos_validos_por_accion():
    for action, reasons in REASONS.items():
        for reason in reasons:
            assert _entry(action, reason)["reason"] == reason


@pytest.mark.parametrize("action,reason", [
    ("edit", "duplicada"),        # motivo de otra acción
    ("borrar", "otro"),           # acción inexistente
    ("delete", ""),
])
def test_motivo_o_accion_invalidos(action, reason):
    with pytest.raises(InvalidFeedback):
        build_entry(action=action, reason=reason, piece_id="t1")


def test_falta_piece_id():
    with pytest.raises(InvalidFeedback):
        build_entry(action="edit", reason="otro", piece_id="")


def test_nota_se_recorta_y_vacia_es_none():
    assert len(_entry(note="x" * 999)["note"]) == 300
    assert _entry(note="   ")["note"] is None


def test_append_no_muta_y_tiene_tope():
    bd = {"otra": 1}
    out = append_entry(bd, _entry())
    assert "correction_feedback" not in bd and out["otra"] == 1
    for _ in range(400):
        out = append_entry(out, _entry())
    assert len(out["correction_feedback"]) == 300


def test_resumen_cuenta_motivos_y_marcas():
    a = append_entry(None, _entry("edit", "leyo_mal", was_flagged=True))
    a = append_entry(a, _entry("delete", "duplicada"))
    b = append_entry(None, _entry("edit", "leyo_mal"))
    r = summarize([a, b, None])
    assert r["total"] == 3
    assert r["por_accion"] == {"edit": 2, "delete": 1}
    assert r["por_motivo"]["edit:leyo_mal"] == 2
    assert (r["corregidas_que_estaban_marcadas"], r["corregidas_sin_marca"]) == (1, 2)


@pytest.mark.asyncio
async def test_endpoint_guarda_y_resume(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="T", project="P", material="M",
                         status=QuoteStatus.DRAFT, quote_breakdown={"x": 1}))
    await db_session.commit()
    body = {"action": "delete", "reason": "no_existe_en_plano", "piece_id": "t2",
            "piece_label": "Mesada 2", "was_flagged": True,
            "before": {"width_mm": 1800, "depth_mm": 900, "quantity": 1}}
    r = await client.post(f"/api/quotes/{qid}/despiece-feedback", json=body)
    assert r.status_code == 200 and r.json() == {"ok": True}
    s = (await client.get("/api/despiece-feedback/summary")).json()
    assert s["por_motivo"]["delete:no_existe_en_plano"] >= 1
    # el resto del breakdown se conserva
    q = (await client.get(f"/api/quotes/{qid}")).json()
    assert q["quote_breakdown"]["x"] == 1
    assert q["quote_breakdown"]["correction_feedback"][0]["piece_id"] == "t2"


@pytest.mark.asyncio
async def test_endpoint_rechaza_motivo_invalido_y_quote_inexistente(client, db_session):
    from app.models.quote import Quote, QuoteStatus
    qid = str(uuid.uuid4())
    db_session.add(Quote(id=qid, client_name="T", project="P", material="M", status=QuoteStatus.DRAFT))
    await db_session.commit()
    bad = {"action": "edit", "reason": "inventado", "piece_id": "t1"}
    assert (await client.post(f"/api/quotes/{qid}/despiece-feedback", json=bad)).status_code == 422
    ok = {"action": "edit", "reason": "otro", "piece_id": "t1"}
    assert (await client.post(f"/api/quotes/{uuid.uuid4()}/despiece-feedback", json=ok)).status_code == 404


def test_motivos_del_frontend_coinciden_con_el_backend():
    """web/src/lib/despieceReasons.ts es espejo de REASONS: si divergen, el
    backend rechazaría el clic del operador con 422."""
    import re
    from pathlib import Path

    ts = Path(__file__).resolve().parents[2] / "web/src/lib/despieceReasons.ts"
    text = ts.read_text()
    for action, reasons in REASONS.items():
        block = re.search(rf"\b{action}: \[(.*?)\n  \]", text, re.S).group(1)
        assert set(re.findall(r'code: "(\w+)"', block)) == set(reasons), action
