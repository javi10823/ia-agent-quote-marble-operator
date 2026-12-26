"""Tests de `GET /api/quotes/{quote_id}/pieces` · sub-PR despiece-real-wire.

Cobertura:
- Quote con dual_read_result · tramos + zócalos → serializa al shape Piece
- Quote sin dual_read_result → status="pending", lista vacía
- Quote con dual_read_result pero sectores vacíos → status="failed"
- Quote inexistente → 404
- Helper _serialize_dual_read_to_pieces · tests unitarios del mapeo
"""
from __future__ import annotations

import uuid

import pytest

from app.modules.agent.router import _serialize_dual_read_to_pieces, _field_valor


# ── Helpers ─────────────────────────────────────────────────────────────────


def _seed_quote(db_session, quote_id: str, breakdown: dict | None = None):
    """Inserta una quote draft con el breakdown dado (o None)."""
    from app.models.quote import Quote, QuoteStatus

    db_session.add(
        Quote(
            id=quote_id,
            client_name="Test Client",
            project="Cocina test",
            material="Silestone Blanco Norte",
            status=QuoteStatus.DRAFT,
            quote_breakdown=breakdown,
        )
    )


def _field(valor: float) -> dict:
    """FieldValue shape usado por dual_read_result."""
    return {"valor": valor, "opus": None, "sonnet": None, "status": "CONFIRMADO"}


# ── Tests del helper de serialización ───────────────────────────────────────


class TestFieldValor:
    def test_extracts_from_dict_shape(self):
        assert _field_valor({"valor": 2.5}) == 2.5

    def test_extracts_from_plain_number(self):
        assert _field_valor(1.5) == 1.5
        assert _field_valor(3) == 3.0

    def test_none_returns_none(self):
        assert _field_valor(None) is None

    def test_dict_without_valor_returns_none(self):
        assert _field_valor({"opus": 1.0}) is None

    def test_invalid_valor_returns_none(self):
        assert _field_valor({"valor": "abc"}) is None


class TestSerializeDualRead:
    def test_empty_dual_read(self):
        assert _serialize_dual_read_to_pieces({}) == []
        assert _serialize_dual_read_to_pieces(None) == []

    def test_single_mesada_no_zocalos(self):
        dr = {
            "sectores": [{
                "tramos": [{
                    "id": "t1",
                    "descripcion": "Mesada principal",
                    "largo_m": _field(2.5),
                    "ancho_m": _field(0.6),
                    "quantity": 1,
                    "zocalos": [],
                }]
            }]
        }
        pieces = _serialize_dual_read_to_pieces(dr)
        assert len(pieces) == 1
        p = pieces[0]
        assert p["id"] == "t1"
        assert p["type"] == "encimera"
        assert p["label"] == "Mesada principal"
        assert p["width_mm"] == 2500.0
        assert p["depth_mm"] == 600.0
        assert p["quantity"] == 1
        assert p["origin"] == "IA"

    def test_mesada_manual_flag_maps_to_editado(self):
        dr = {
            "sectores": [{
                "tramos": [{
                    "id": "t1",
                    "descripcion": "Mesada principal",
                    "largo_m": _field(2.5),
                    "ancho_m": _field(0.6),
                    "_manual": True,
                }]
            }]
        }
        pieces = _serialize_dual_read_to_pieces(dr)
        assert pieces[0]["origin"] == "EDITADO"

    def test_mesada_with_zocalos_emits_one_piece_per_zocalo(self):
        dr = {
            "sectores": [{
                "tramos": [{
                    "id": "t1",
                    "descripcion": "Mesada principal",
                    "largo_m": _field(2.5),
                    "ancho_m": _field(0.6),
                    "zocalos": [
                        {"lado": "trasero", "ml": 2.5, "alto_m": 0.05, "quantity": 1},
                        {"lado": "lateral_izq", "ml": 0.6, "alto_m": 0.05, "quantity": 1},
                    ],
                }]
            }]
        }
        pieces = _serialize_dual_read_to_pieces(dr)
        # 1 mesada + 2 zócalos
        assert len(pieces) == 3
        assert pieces[0]["type"] == "encimera"
        assert pieces[1]["type"] == "zocalo"
        assert pieces[1]["label"] == "Zócalo trasero"
        assert pieces[1]["width_mm"] == 2500.0
        assert pieces[1]["depth_mm"] == 50.0
        assert pieces[2]["label"] == "Zócalo lateral_izq"

    def test_tramo_sin_medida_se_muestra_para_completar(self):
        """Antes se ocultaba y el despiece parecía vacío; ahora sale con 0 y VERIFICAR."""
        dr = {
            "sectores": [{
                "tramos": [
                    {"id": "t1", "descripcion": "Sin medidas"},  # falta largo/ancho
                    {
                        "id": "t2",
                        "descripcion": "Mesada válida",
                        "largo_m": _field(2.0),
                        "ancho_m": _field(0.6),
                    },
                    {
                        "id": "t3",
                        "descripcion": "Mesada 1 — revisar",
                        "largo_m": {"valor": None, "status": "DUDOSO"},
                        "ancho_m": {"valor": 0.6, "status": "DUDOSO"},
                    },
                ]
            }]
        }
        pieces = _serialize_dual_read_to_pieces(dr)
        assert [p["id"] for p in pieces] == ["t1", "t2", "t3"]
        assert [p["needs_review"] for p in pieces] == [True, False, True]
        assert pieces[2]["width_mm"] == 0 and pieces[2]["depth_mm"] == 600.0
        assert "Falta una medida" in pieces[2]["review_reason"]

    def test_quantity_int_coerced(self):
        dr = {
            "sectores": [{
                "tramos": [{
                    "id": "t1",
                    "descripcion": "Mesada",
                    "largo_m": _field(1.0),
                    "ancho_m": _field(0.6),
                    "quantity": "24",
                }]
            }]
        }
        pieces = _serialize_dual_read_to_pieces(dr)
        assert pieces[0]["quantity"] == 24

    def test_quantity_invalid_defaults_to_one(self):
        dr = {
            "sectores": [{
                "tramos": [{
                    "id": "t1",
                    "descripcion": "Mesada",
                    "largo_m": _field(1.0),
                    "ancho_m": _field(0.6),
                    "quantity": "abc",
                }]
            }]
        }
        pieces = _serialize_dual_read_to_pieces(dr)
        assert pieces[0]["quantity"] == 1


# ── Tests del endpoint REST ─────────────────────────────────────────────────


@pytest.mark.asyncio
class TestListPiecesEndpoint:
    async def test_404_quote_not_found(self, client):
        random_id = str(uuid.uuid4())
        r = await client.get(f"/api/quotes/{random_id}/pieces")
        assert r.status_code == 404
        assert r.json()["detail"] == "quote_not_found"

    async def test_pending_when_no_breakdown(self, client, db_session):
        qid = str(uuid.uuid4())
        _seed_quote(db_session, qid, breakdown=None)
        await db_session.commit()
        r = await client.get(f"/api/quotes/{qid}/pieces")
        assert r.status_code == 200
        data = r.json()
        assert data["pieces"] == []
        assert data["status"] == "pending"

    async def test_pending_when_breakdown_has_no_dual_read(self, client, db_session):
        qid = str(uuid.uuid4())
        _seed_quote(db_session, qid, breakdown={"other_key": "x"})
        await db_session.commit()
        r = await client.get(f"/api/quotes/{qid}/pieces")
        assert r.status_code == 200
        assert r.json()["status"] == "pending"

    async def test_failed_when_dual_read_has_no_valid_tramos(self, client, db_session):
        qid = str(uuid.uuid4())
        _seed_quote(db_session, qid, breakdown={"dual_read_result": {"sectores": []}})
        await db_session.commit()
        r = await client.get(f"/api/quotes/{qid}/pieces")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "failed"
        assert "no detectó piezas" in data["warnings"][0].lower()

    async def test_done_with_real_text_dispiece_shape(self, client, db_session):
        """Brief solo texto · `parsed_pieces_to_card()` produce este shape."""
        qid = str(uuid.uuid4())
        breakdown = {
            "dual_read_result": {
                "source": "TEXT",
                "sectores": [{
                    "id": "sector_1",
                    "tipo": "cocina",
                    "tramos": [
                        {
                            "id": "t1",
                            "descripcion": "Mesada principal",
                            "largo_m": _field(2.5),
                            "ancho_m": _field(0.6),
                            "quantity": 1,
                            "_manual": True,
                            "zocalos": [{
                                "lado": "trasero",
                                "ml": 2.5,
                                "alto_m": 0.05,
                                "quantity": 1,
                            }],
                        },
                        {
                            "id": "t2",
                            "descripcion": "Mesada isla",
                            "largo_m": _field(1.8),
                            "ancho_m": _field(0.9),
                            "quantity": 1,
                            "_manual": True,
                            "zocalos": [],
                        },
                    ],
                }],
            }
        }
        _seed_quote(db_session, qid, breakdown=breakdown)
        await db_session.commit()

        r = await client.get(f"/api/quotes/{qid}/pieces")
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] == "done"
        # 2 mesadas + 1 zócalo
        assert len(data["pieces"]) == 3
        labels = [p["label"] for p in data["pieces"]]
        assert "Mesada principal" in labels
        assert "Mesada isla" in labels
        assert "Zócalo trasero" in labels
        # Origen EDITADO porque tramos tienen _manual=True
        mesadas = [p for p in data["pieces"] if p["type"] == "encimera"]
        assert all(p["origin"] == "EDITADO" for p in mesadas)
        # _manual flag NO se expone al frontend
        for p in data["pieces"]:
            assert "_manual" not in p


class TestTramoDelBriefNoEsEditado:
    """`_manual` habilita edición; un tramo parseado del brief (`_from_text`)
    no es una edición del operador → origin IA, no EDITADO."""

    def test_tramo_from_text_es_ia(self):
        dr = {
            "sectores": [{
                "tramos": [{
                    "id": "t1",
                    "descripcion": "Mesada",
                    "largo_m": _field(2.4),
                    "ancho_m": _field(0.6),
                    "_manual": True,
                    "_from_text": True,
                }]
            }]
        }
        assert _serialize_dual_read_to_pieces(dr)[0]["origin"] == "IA"

    def test_text_parser_marca_from_text(self):
        from app.modules.quote_engine.text_parser import parsed_pieces_to_card as build
        dr = build({
            "pieces": [
                {"description": "Mesada tramo 1", "largo": 2.4, "prof": 0.6},
                {"description": "Zócalo", "largo": 2.4, "alto": 0.07},
            ]
        })
        assert dr is not None
        tramo = dr["sectores"][0]["tramos"][0]
        assert tramo["_manual"] is True and tramo["_from_text"] is True
        assert _serialize_dual_read_to_pieces(dr)[0]["origin"] == "IA"


# ── Pedidos del chatbot (source="web") ──────────────────────────────────────
# Bug 02/12/2026: un pedido del chatbot con mesada 3,50 × 0,60 + zócalo abría el despiece con
# «0 piezas» y sin error, porque solo se leía `dual_read_result` (que el chatbot no genera).


def _seed_web_quote(db_session, quote_id: str, pieces: list | None, breakdown: dict | None = None):
    from app.models.quote import Quote, QuoteStatus

    db_session.add(
        Quote(
            id=quote_id,
            client_name="Cliente chatbot",
            project="Cocina",
            material="GRANITO MARRON COCO 2 ESP",
            status=QuoteStatus.PENDING,
            source="web",
            pieces=pieces,
            quote_breakdown=breakdown if breakdown is not None else {"ok": True, "material_m2": 2.28},
        )
    )


@pytest.mark.asyncio
class TestPedidoDelChatbot:
    PIEZAS = [
        {"description": "Mesada", "largo": 3.5, "prof": 0.6, "alto": None},
        {"description": "Zócalo", "largo": 3.5, "prof": None, "alto": 0.05},
    ]

    async def test_muestra_las_piezas_que_cargo_el_cliente(self, client, db_session):
        qid = f"web-{uuid.uuid4()}"
        _seed_web_quote(db_session, qid, self.PIEZAS)
        await db_session.commit()
        r = await client.get(f"/api/quotes/{qid}/pieces")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "done"
        medidas = sorted((p["width_mm"], p.get("depth_mm")) for p in data["pieces"])
        assert medidas == sorted([(3500, 600), (3500, 50)])

    async def test_el_despiece_queda_guardado_y_se_puede_editar(self, client, db_session):
        qid = f"web-{uuid.uuid4()}"
        _seed_web_quote(db_session, qid, self.PIEZAS)
        await db_session.commit()
        await client.get(f"/api/quotes/{qid}/pieces")
        r = await client.post(f"/api/quotes/{qid}/pieces", json={"type": "encimera", "width_mm": 1000, "depth_mm": 600})
        assert r.status_code == 200, r.text
        assert len([p for p in r.json()["pieces"] if p["width_mm"] == 1000]) == 1
        # El cálculo que ya traía el pedido no se pierde al armar el despiece.
        r2 = await client.get(f"/api/quotes/{qid}")
        assert r2.json()["quote_breakdown"]["ok"] is True

    async def test_sin_medidas_avisa_y_deja_cargar_a_mano(self, client, db_session):
        qid = f"web-{uuid.uuid4()}"
        _seed_web_quote(db_session, qid, None, breakdown={})
        await db_session.commit()
        r = await client.get(f"/api/quotes/{qid}/pieces")
        data = r.json()
        assert data["status"] == "failed"
        assert "chatbot" in data["warnings"][0]
        r = await client.post(f"/api/quotes/{qid}/pieces", json={"type": "encimera", "width_mm": 2000, "depth_mm": 600})
        assert r.status_code == 200, r.text
        assert len(r.json()["pieces"]) == 1

    async def test_no_pisa_un_despiece_existente(self, client, db_session):
        qid = f"web-{uuid.uuid4()}"
        dr = {"sectores": [{"tramos": [{"id": "t1", "descripcion": "Editada", "largo_m": _field(2.0),
                                         "ancho_m": _field(0.6), "quantity": 1, "zocalos": []}]}]}
        _seed_web_quote(db_session, qid, self.PIEZAS, breakdown={"dual_read_result": dr})
        await db_session.commit()
        data = (await client.get(f"/api/quotes/{qid}/pieces")).json()
        assert [p["width_mm"] for p in data["pieces"]] == [2000]

    async def test_pedido_del_operador_sigue_igual(self, client, db_session):
        qid = str(uuid.uuid4())
        _seed_quote(db_session, qid, breakdown={"other_key": "x"})
        await db_session.commit()
        assert (await client.get(f"/api/quotes/{qid}/pieces")).json()["status"] == "pending"
