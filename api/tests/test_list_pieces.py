"""Tests for list_pieces tool — the deterministic source of truth for Paso 1 visible output."""

import pytest
from app.modules.quote_engine.calculator import list_pieces, calculate_quote
from app.modules.agent.agent import AgentService


# ── Unit tests: list_pieces function ─────────────────────────────────────────

class TestListPieces:
    """Verify list_pieces returns correct labels and total m² for display."""

    def test_alvaro_torres_case(self):
        """The exact case from the bug report."""
        result = list_pieces([
            {"description": "Mesada tramo 1", "largo": 4.10, "prof": 0.65},
            {"description": "Mesada tramo 2", "largo": 2.80, "prof": 0.65},
            {"description": "Zócalo", "largo": 6.90, "alto": 0.05},
        ])

        assert result["ok"]

        # Total = suma EXACTA redondeada una vez (regla del dueño 18/12/2026):
        # 2.665 + 1.82 + 0.345 = 4.83 (antes 4.84 sumando lo redondeado por pieza)
        assert result["total_m2"] == 4.83, f"Expected 4.83, got {result['total_m2']}"

        # Check each piece label
        labels = [p["label"] for p in result["pieces"]]

        # Mesada tramo 1: >3m → must have "2 TRAMOS"
        assert any("tramo 1" in l.lower() and "2 TRAMOS" in l for l in labels), f"Mesada tramo 1 missing 2 TRAMOS: {labels}"

        # Mesada tramo 2: <3m → no "2 TRAMOS"
        tramo2 = [l for l in labels if "tramo 2" in l.lower()]
        assert len(tramo2) == 1
        assert "2 TRAMOS" not in tramo2[0]

        # Zócalo: must use "ml" format, NOT "×" format
        zocalo = [l for l in labels if "ZOC" in l]
        assert len(zocalo) == 1
        assert "ML" in zocalo[0], f"Zócalo should show ML: {zocalo[0]}"
        assert "ZOC" in zocalo[0], f"Zócalo should show ZOC: {zocalo[0]}"
        assert "6.90" in zocalo[0]

    def test_zocalo_included_in_total(self):
        """Zócalo m² must be included in total."""
        result = list_pieces([
            {"description": "Mesada", "largo": 2.0, "prof": 0.6},
            {"description": "Zócalo", "largo": 2.0, "alto": 0.05},
        ])
        assert result["ok"]
        # 2.0×0.6=1.2 + 2.0×0.05=0.1 = 1.3
        assert result["total_m2"] == 1.3

    def test_zocalo_label_format(self):
        """Zócalo must render as 'X.XXML X Y.YY ZOC'."""
        result = list_pieces([
            {"description": "Zócalo trasero", "largo": 3.50, "alto": 0.05},
        ])
        label = result["pieces"][0]["label"]
        assert "ML" in label
        assert "ZOC" in label
        assert "3.50" in label
        assert "0.05" in label

    def test_mesada_3m_gets_2_tramos(self):
        """Mesada ≥ 3m must show '(SE REALIZA EN 2 TRAMOS)'."""
        result = list_pieces([
            {"description": "Mesada cocina", "largo": 3.50, "prof": 0.65},
        ])
        label = result["pieces"][0]["label"]
        assert "2 TRAMOS" in label

    def test_mesada_under_3m_no_tramos(self):
        result = list_pieces([
            {"description": "Mesada", "largo": 2.50, "prof": 0.60},
        ])
        label = result["pieces"][0]["label"]
        assert "2 TRAMOS" not in label

    def test_multiple_identical_pieces(self):
        """Duplicate pieces should be grouped with quantity."""
        result = list_pieces([
            {"description": "Mesada", "largo": 1.0, "prof": 0.6},
            {"description": "Mesada", "largo": 1.0, "prof": 0.6},
            {"description": "Mesada", "largo": 1.0, "prof": 0.6},
        ])
        assert result["ok"]
        assert len(result["pieces"]) == 1
        assert result["pieces"][0].get("qty") == 3
        assert result["total_m2"] == 1.8

    def test_consistency_with_calculate_quote(self):
        """list_pieces total_m2 must match calculate_quote material_m2."""
        pieces = [
            {"description": "Mesada tramo 1", "largo": 4.10, "prof": 0.65},
            {"description": "Mesada tramo 2", "largo": 2.80, "prof": 0.65},
            {"description": "Zócalo", "largo": 6.90, "alto": 0.05},
        ]
        lp_result = list_pieces(pieces)
        cq_result = calculate_quote({
            "client_name": "Test",
            "project": "Cocina",
            "material": "Silestone Blanco Norte",
            "pieces": pieces,
            "localidad": "Rosario",
            "plazo": "30 dias",
        })
        assert lp_result["total_m2"] == cq_result["material_m2"], (
            f"list_pieces={lp_result['total_m2']} vs calculate_quote={cq_result['material_m2']}"
        )


# ── Agent tool dispatch test ─────────────────────────────────────────────────

class TestListPiecesToolDispatch:
    """Verify the tool is callable through the agent handler."""

    @pytest.mark.asyncio
    async def test_agent_dispatches_list_pieces(self, db_session):
        """Agent must route list_pieces tool correctly."""
        import uuid
        from app.models.quote import Quote, QuoteStatus

        qid = f"test-{uuid.uuid4()}"
        quote = Quote(id=qid, client_name="", project="", messages=[], status=QuoteStatus.DRAFT)
        db_session.add(quote)
        await db_session.commit()

        agent = AgentService()
        result = await agent._execute_tool(
            "list_pieces",
            {"pieces": [
                {"description": "Mesada tramo 1", "largo": 4.10, "prof": 0.65},
                {"description": "Mesada tramo 2", "largo": 2.80, "prof": 0.65},
                {"description": "Zócalo", "largo": 6.90, "alto": 0.05},
            ]},
            quote_id=qid,
            db=db_session,
        )

        assert result["ok"]
        assert result["total_m2"] == 4.83

        labels = [p["label"] for p in result["pieces"]]
        zocalo = [l for l in labels if "ZOC" in l]
        assert "ML" in zocalo[0]
        assert "ZOC" in zocalo[0]


class TestMesadaConZocaloNoCollapsed:
    """Regression: 'Mesada recta c/zócalo h:10cm' must render as MESADA, not ZOC.

    Bug DINALE 14/04/2026: el PDF colapsaba todas las tipologías edificio
    (ME01-B, ME02-B, etc.) con descripciones tipo "Mesada recta c/zócalo h:10cm"
    a filas "X.XXML X 0.60 ZOC" porque el check `"zócalo" in desc` matcheaba
    la palabra dentro de la descripción. Solo deben colapsarse piezas cuya
    descripción EMPIECE con "zócalo".
    """

    def test_mesada_con_zocalo_keeps_description(self):
        result = list_pieces([
            {"description": "ME01-B Mesada recta c/zócalo h:10cm", "largo": 2.15, "prof": 0.60},
        ])
        assert result["ok"]
        label = result["pieces"][0]["label"]
        # Must preserve full description, NOT collapse to "ZOC"
        assert "Mesada recta" in label
        assert "ME01-B" in label
        assert "ZOC" not in label

    def test_mesada_con_zocalo_alto_50cm(self):
        """ME04-B con zócalo h:50cm sigue siendo mesada."""
        result = list_pieces([
            {"description": "Mesada recta c/zócalo h:50cm", "largo": 2.30, "prof": 0.60},
        ])
        label = result["pieces"][0]["label"]
        assert "Mesada" in label
        assert "ZOC" not in label

    def test_pure_zocalo_still_collapses(self):
        """Zócalo puro (descripción empieza con 'Zócalo') se sigue colapsando."""
        result = list_pieces([
            {"description": "Zócalo trasero", "largo": 3.50, "alto": 0.05},
        ])
        label = result["pieces"][0]["label"]
        assert "ZOC" in label
        assert "ML" in label

    def test_calculate_quote_sectors_keep_mesada_label(self):
        """calculate_quote (código en sectors) también debe preservar label."""
        result = calculate_quote({
            "client_name": "TEST",
            "project": "Cocina",
            "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "pieces": [
                {"description": "ME01-B Mesada recta c/zócalo h:10cm",
                 "largo": 2.15, "prof": 0.60, "m2_override": 1.625},
                {"description": "ME04-B Mesada recta c/zócalo h:50cm",
                 "largo": 2.30, "prof": 0.60, "quantity": 4, "m2_override": 3.130},
            ],
            "localidad": "rosario",
            "plazo": "4 meses",
            "is_edificio": True,
            "colocacion": False,
            "pileta": "empotrada_cliente",
        })
        assert result.get("ok"), result
        sectors = result.get("sectors", [])
        assert sectors
        labels = sectors[0]["pieces"]
        # Ninguno debe ser ZOC puro: el brief tiene solo mesadas c/zócalo
        assert not any(" ZOC" in lbl.split("*")[0].rstrip() for lbl in labels), labels
        # Debe preservar "Mesada" en los labels
        assert any("Mesada" in lbl for lbl in labels), labels


class TestFrentinDoesNotDoubleCountMaterial:
    """Regla anterior (`frentin.suma_material = false`): faldón/frentín listado como
    pieza separada NO suma m² al material (DINALE 14/04/2026). Desde el 30/11/2026 el
    default es sumar, como Dux (ver TestFaldonSumaMaterialComoDux); estos tests fijan
    el comportamiento con la opción apagada.

    Antes del fix: brief "Faldón recto — 2.90 ml" se convertía en una
    pieza con prof=0.05 default → sumaba 0.145 m² al material bruto
    Y al mismo tiempo se cobraba MO "Armado frentín" por 2.90 ml →
    doble cobro.
    """

    @pytest.fixture(autouse=True)
    def _regla_vieja(self, monkeypatch):
        monkeypatch.setattr(
            "app.modules.quote_engine.calculator._faldon_suma_material", lambda: False
        )

    def test_faldon_excluded_from_material_m2(self):
        from app.modules.quote_engine.calculator import calculate_m2
        total, details = calculate_m2([
            {"description": "Mesada", "largo": 2.15, "prof": 0.60, "m2_override": 1.625},
            {"description": "Faldón recto", "largo": 2.90, "prof": 0.05},
        ])
        # Solo la mesada contribuye. m2_override=1.625 → half-up 2dec = 1.63.
        assert total == 1.63, f"Expected 1.63 (half-up de 1.625, faldón no se suma), got {total}"
        faldon = next(d for d in details if "Faldón" in d["description"])
        assert faldon["_is_frentin"] is True
        assert faldon["m2"] == 0, f"Faldón m² debe ser 0: {faldon}"

    def test_frentin_piece_same_treatment(self):
        """'Frentín' (sin tilde) debe comportarse igual."""
        from app.modules.quote_engine.calculator import calculate_m2
        total, _ = calculate_m2([
            {"description": "Mesada", "largo": 2.0, "prof": 0.60},
            {"description": "Frentin recto", "largo": 1.80, "prof": 0.10},
        ])
        # Solo mesada: 2.0 × 0.6 = 1.2
        assert total == 1.2, f"Expected 1.2, got {total}"

    def test_list_pieces_faldon_label_uses_ml(self):
        """list_pieces para Paso 1 renderiza faldón como 'X.XXML FALDON'."""
        result = list_pieces([
            {"description": "Mesada", "largo": 2.15, "prof": 0.60},
            {"description": "Faldón recto", "largo": 2.90, "prof": 0.05},
        ])
        labels = [p["label"] for p in result["pieces"]]
        faldon = [l for l in labels if "FALDON" in l]
        assert len(faldon) == 1, f"Expected 1 FALDON label, got: {labels}"
        assert "2.90ML" in faldon[0], f"Expected 'X.XXML FALDON', got: {faldon[0]}"

    def test_sectors_label_includes_quantity_multiplier(self):
        """PR #14 (B3) — labels en sectors deben incluir (×N) cuando
        quantity > 1. Caso DINALE: ME04-B con 4 unidades, ME04b-B con 2.
        Antes solo se agrupaban duplicados textuales, no piezas con qty
        explícito."""
        from app.modules.quote_engine.calculator import calculate_quote
        result = calculate_quote({
            "client_name": "DINALE", "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "project": "Cocina",
            "pieces": [
                {"description": "ME01-B Mesada recta c/zócalo h:10cm",
                 "largo": 2.15, "prof": 0.60, "m2_override": 1.625},
                {"description": "ME04-B Mesada recta c/zócalo h:50cm",
                 "largo": 2.30, "prof": 0.60, "quantity": 4, "m2_override": 12.520},
                {"description": "ME04b-B Mesada recta",
                 "largo": 1.45, "prof": 0.50, "quantity": 2, "m2_override": 1.840},
            ],
            "localidad": "rosario", "plazo": "4 meses",
            "is_edificio": True, "colocacion": False,
            "pileta": "empotrada_cliente",
        })
        assert result.get("ok"), result
        sectors = result.get("sectors", [])
        labels = sectors[0]["pieces"]
        # ME01-B (qty=1) — sin multiplicador
        me01 = [l for l in labels if "ME01-B" in l]
        assert me01 and "(×" not in me01[0], f"qty=1 no debe llevar (×N): {me01}"
        # ME04-B (qty=4) — con multiplicador
        me04 = [l for l in labels if "ME04-B" in l]
        assert me04 and "(×4)" in me04[0], f"qty=4 debe mostrar (×4): {me04}"
        # ME04b-B (qty=2) — con multiplicador
        me04b = [l for l in labels if "ME04b-B" in l]
        assert me04b and "(×2)" in me04b[0], f"qty=2 debe mostrar (×2): {me04b}"

    def test_total_mo_distinct_from_grand_total(self):
        """PR #11 — TOTAL MO != GRAND TOTAL. Antes el render usaba total_ars
        (que es el grand total para ARS) en la fila 'TOTAL MO', dando la
        impresión de que MO == grand total."""
        from app.modules.quote_engine.calculator import (
            calculate_quote, build_deterministic_paso2,
        )
        r = calculate_quote({
            "client_name": "DINALE",
            "project": "Cocina",
            "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.60, "m2_override": 31.37}],
            "localidad": "rosario", "plazo": "4 meses",
            "is_edificio": True, "colocacion": False,
            "pileta": "empotrada_cliente", "pileta_qty": 19,
            "discount_pct": 15, "mo_discount_pct": 5,
        })
        # Calc result expone total_mo_ars (subtotal MO solo)
        assert "total_mo_ars" in r
        assert r["total_mo_ars"] < r["total_ars"], (
            f"MO subtotal ({r['total_mo_ars']}) debe ser < grand total "
            f"({r['total_ars']}) cuando hay material"
        )
        out = build_deterministic_paso2(r)
        # La fila TOTAL MO debe mostrar el subtotal MO, NO el grand total
        import re
        mo_row_match = re.search(r'\*\*TOTAL MO\*\*[^|]*\|[^|]*\|[^|]*\|[^|]*\|[^|]*\*\*\$([\d.]+)', out)
        if not mo_row_match:
            # try simpler format (residential, fewer columns)
            mo_row_match = re.search(r'\*\*TOTAL MO\*\*[^|]*\|[^|]*\|[^|]*\|[^|]*\*\*\$([\d.]+)', out)
        assert mo_row_match, f"No TOTAL MO row found in:\n{out}"
        rendered_mo = int(mo_row_match.group(1).replace(".", ""))
        assert rendered_mo == r["total_mo_ars"], (
            f"TOTAL MO render ({rendered_mo}) debe igualar total_mo_ars "
            f"({r['total_mo_ars']}), NO total_ars ({r['total_ars']})"
        )

    def test_grand_total_visually_emphasized(self):
        """PR #11 — Grand Total debe destacarse visualmente en el render
        para que el operador lo identifique de un vistazo."""
        from app.modules.quote_engine.calculator import (
            calculate_quote, build_deterministic_paso2,
        )
        r = calculate_quote({
            "client_name": "T", "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "project": "Cocina",
            "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.60}],
            "localidad": "rosario", "plazo": "30 dias",
            "is_edificio": True, "colocacion": False,
            "pileta": "empotrada_cliente",
        })
        out = build_deterministic_paso2(r)
        assert "## 💰 GRAND TOTAL" in out, "Grand total debe usar heading h2 con emoji"
        assert "### " in out, "Grand total amount debe usar heading h3"

    def test_frentin_qty_uses_ml_unit(self):
        """PR #12 — La fila de Armado frentín en MO debe decir 'ml' no 'm²'."""
        from app.modules.quote_engine.calculator import (
            calculate_quote, build_deterministic_paso2,
        )
        r = calculate_quote({
            "client_name": "T", "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "project": "Cocina",
            "pieces": [
                {"description": "Mesada", "largo": 2.0, "prof": 0.60, "m2_override": 5.0},
                {"description": "Faldón recto", "largo": 2.90, "prof": 0.05},
            ],
            "localidad": "rosario", "plazo": "30 dias",
            "is_edificio": True, "colocacion": False,
            "pileta": "empotrada_cliente", "frentin": True,
        })
        out = build_deterministic_paso2(r)
        # Buscar la fila de Armado frentín y asegurar 'ml' (no 'm²')
        for line in out.splitlines():
            if "Armado frentín" in line or "Armado frentin" in line:
                assert "ml" in line, f"Frentín debe usar 'ml': {line}"
                assert "m²" not in line, f"Frentín NO debe decir 'm²': {line}"
                break
        else:
            raise AssertionError(f"No 'Armado frentín' row found:\n{out}")

    def test_build_paso2_omits_faldon_row(self):
        """PR #9 — el render del Paso 2 NO debe incluir fila para faldón.
        DINALE 15/04/2026: aparecía 'Faldón recto 2,9 x 0,05 → 0,00' en
        el bloque material aunque el m² ya era 0 (PR #164)."""
        from app.modules.quote_engine.calculator import build_deterministic_paso2
        calc_result = calculate_quote({
            "client_name": "DINALE",
            "project": "Cocina",
            "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "pieces": [
                {"description": "Mesada", "largo": 2.0, "prof": 0.60, "m2_override": 31.37},
                {"description": "Faldón recto", "largo": 2.90, "prof": 0.05},
            ],
            "localidad": "rosario",
            "plazo": "4 meses",
            "is_edificio": True,
            "colocacion": False,
            "pileta": "empotrada_cliente",
            "frentin": True,
        })
        paso2 = build_deterministic_paso2(calc_result)
        # No debe haber línea de tabla 'Faldón' en el bloque material
        material_section = paso2.split("MANO DE OBRA")[0] if "MANO DE OBRA" in paso2 else paso2
        assert "Faldón" not in material_section and "Faldon" not in material_section, (
            f"Faldón no debe renderizarse en bloque material. Got:\n{material_section}"
        )
        # Pero SÍ debe seguir apareciendo Armado frentín en MO
        assert "frentín" in paso2.lower() or "frentin" in paso2.lower()

    def test_calculate_quote_faldon_as_mo_only(self):
        """calculate_quote completo: faldón NO suma material, sí genera
        línea MO 'Armado frentín' con ml (no m²)."""
        result = calculate_quote({
            "client_name": "DINALE",
            "project": "Cocina",
            "material": "GRANITO GRIS MARA EXTRA 2 ESP",
            "pieces": [
                {"description": "Mesada", "largo": 2.0, "prof": 0.60, "m2_override": 31.37},
                {"description": "Faldón recto", "largo": 2.90, "prof": 0.05},
            ],
            "localidad": "rosario",
            "plazo": "4 meses",
            "is_edificio": True,
            "colocacion": False,
            "pileta": "empotrada_cliente",
            "frentin": True,
        })
        assert result.get("ok"), result
        # Material m²: solo la mesada (31.37), NO incluye 0.145 del faldón
        assert result["material_m2"] == 31.37, (
            f"material_m2 debe ser 31.37, got {result['material_m2']}"
        )
        # MO incluye Armado frentín con 2.90 ml
        mo = result["mo_items"]
        frentin_mo = [m for m in mo if "frentín" in m["description"].lower() or "frentin" in m["description"].lower()]
        assert len(frentin_mo) == 1
        assert frentin_mo[0]["quantity"] == 2.90


# ── Verify list_pieces is in TOOLS schema ────────────────────────────────────

class TestListPiecesInToolSchema:
    def test_tool_registered(self):
        from app.modules.agent.agent import TOOLS
        tool_names = [t["name"] for t in TOOLS]
        assert "list_pieces" in tool_names

    def test_tool_schema_has_pieces(self):
        from app.modules.agent.agent import TOOLS
        tool = next(t for t in TOOLS if t["name"] == "list_pieces")
        assert "pieces" in tool["input_schema"]["properties"]
        assert tool["input_schema"]["properties"]["pieces"]["type"] == "array"


class TestFaldonSumaMaterialComoDux:
    """Desde el 30/11/2026 el faldón suma m² al material y además cobra FALDON + CORTE45,
    como los presupuestos reales de Dux (7222, 7253, 7254). Cifras de esos PDFs."""

    def test_bano_dux_7222_cobra_0_66_m2(self):
        from app.modules.quote_engine.calculator import calculate_m2
        total, details = calculate_m2([
            {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
            {"description": "Zócalo", "largo": 1.8, "alto": 0.1},
            {"description": "Faldón", "largo": 1.2, "alto": 0.1},
        ])
        assert total == 0.66                      # 0,36 + 0,18 + 0,12 (sin faldón serían 0,54)
        faldon = next(d for d in details if d["description"] == "Faldón")
        assert faldon["_is_frentin"] is True and faldon["m2"] == 0.12

    def test_silvina_dux_7253_bano_cobra_0_7_m2(self):
        from app.modules.quote_engine.calculator import calculate_m2
        total, _ = calculate_m2([
            {"description": "Pieza", "largo": 1.42, "prof": 0.10},
            {"description": "Pieza", "largo": 0.56, "prof": 0.28},
            {"description": "Faldón", "largo": 1.40, "alto": 0.21},
            {"description": "Pieza", "largo": 0.60, "prof": 0.19},
        ])
        assert total == 0.71                      # 0,142+0,1568+0,294+0,114 = 0,7068 exacto; sin faldón serían 0,41

    def test_dinale_dux_7254_con_cantidades(self):
        from app.modules.quote_engine.calculator import calculate_m2
        total, _ = calculate_m2([
            {"description": "Mesada", "largo": 0.8, "prof": 0.5, "quantity": 3},
            {"description": "Faldón", "largo": 0.8, "alto": 0.25, "quantity": 3},
            {"description": "Pieza", "largo": 0.8, "prof": 0.3, "quantity": 3},
            {"description": "Mesada", "largo": 2.02, "prof": 0.5, "quantity": 4},
            {"description": "Faldón", "largo": 2.02, "alto": 0.25, "quantity": 4},
            {"description": "Zócalo", "largo": 2.02, "alto": 0.15, "quantity": 4},
            {"description": "Mesada", "largo": 1.9, "prof": 0.41},
            {"description": "Faldón", "largo": 1.9, "alto": 0.25},
            {"description": "Zócalo", "largo": 1.9, "alto": 0.15},
            {"description": "Mesada", "largo": 1.805, "prof": 0.6},
            {"description": "Zócalo", "largo": 2.4, "alto": 0.1},
            {"description": "Mesada", "largo": 2.96, "prof": 0.6},
            {"description": "Zócalo", "largo": 4.16, "alto": 0.1},
        ])
        assert total == 14.85                     # suma exacta 14,846; Dux cobra 15,2; sin faldones serían 11,75

    def test_el_faldon_sigue_cobrando_mano_de_obra(self):
        from app.modules.quote_engine.calculator import calculate_quote
        r = calculate_quote({
            "client_name": "T", "project": "Baño", "material": "PURASTONE BLANCO PALOMA - 20MM",
            "pieces": [
                {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
                {"description": "Faldón", "largo": 1.2, "alto": 0.1},
            ],
            "localidad": "rosario", "plazo": "30 dias", "colocacion": False,
        })
        assert r.get("ok"), r
        assert any(i["description"] == "Armado frentín" for i in r["mo_items"])
        assert r["material_m2"] >= 0.48            # 0,36 + 0,12 de faldón

    def _baño(self, **extra):
        from app.modules.quote_engine.calculator import calculate_quote
        return calculate_quote({
            "client_name": "T", "project": "Baño", "material": "PURASTONE BLANCO PALOMA - 20MM",
            "pieces": [
                {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
                {"description": "Faldón", "largo": 1.2, "alto": 0.1},
            ],
            "localidad": "rosario", "plazo": "30 dias", "colocacion": False, **extra,
        })

    def test_una_pieza_de_faldon_cobra_mano_de_obra_aunque_nadie_marque_frentin(self):
        r = self._baño()
        assert r.get("ok"), r
        faldon = [i for i in r["mo_items"] if i["description"] == "Armado frentín"]
        assert len(faldon) == 1 and faldon[0]["quantity"] == 1.2

    def test_si_se_dice_explicitamente_sin_frentin_se_respeta(self):
        r = self._baño(frentin=False)
        assert not [i for i in r["mo_items"] if i["description"] == "Armado frentín"]

    def test_los_metros_del_faldon_se_multiplican_por_la_cantidad(self):
        """Dux 7254: faldones 0,80 x3 + 2,02 x4 + 1,90 x1 = 12,38 ml (no 4,72)."""
        from app.modules.quote_engine.calculator import calculate_quote
        r = calculate_quote({
            "client_name": "T", "project": "Dinale", "material": "GRANITO GRIS PERLA 2 ESP",
            "pieces": [
                {"description": "Mesada", "largo": 0.8, "prof": 0.5, "quantity": 3},
                {"description": "Faldón", "largo": 0.8, "alto": 0.25, "quantity": 3},
                {"description": "Mesada", "largo": 2.02, "prof": 0.5, "quantity": 4},
                {"description": "Faldón", "largo": 2.02, "alto": 0.25, "quantity": 4},
                {"description": "Mesada", "largo": 1.9, "prof": 0.41},
                {"description": "Faldón", "largo": 1.9, "alto": 0.25},
            ],
            "localidad": "rosario", "plazo": "40 dias", "colocacion": False,
        })
        assert r.get("ok"), r
        (faldon,) = [i for i in r["mo_items"] if i["description"] == "Armado frentín"]
        assert faldon["quantity"] == 12.38

    def test_con_la_opcion_apagada_vuelve_la_regla_anterior(self, monkeypatch):
        from app.modules.quote_engine.calculator import calculate_m2
        monkeypatch.setattr(
            "app.modules.quote_engine.calculator._faldon_suma_material", lambda: False
        )
        total, _ = calculate_m2([
            {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
            {"description": "Faldón", "largo": 1.2, "alto": 0.1},
        ])
        assert total == 0.36


class TestCorte45SiempreConFaldon:
    """Dux cobra siempre CORTE45 (2 × ml) junto con el faldón (7222, 7254, 6521)."""

    def _quote(self, pieces, **extra):
        from app.modules.quote_engine.calculator import calculate_quote
        return calculate_quote({
            "client_name": "T", "project": "X", "material": "PURASTONE BLANCO PALOMA - 20MM",
            "pieces": pieces, "localidad": "rosario", "plazo": "30 dias", "colocacion": False,
            **extra,
        })

    def _corte(self, r):
        return [i for i in r["mo_items"] if i["description"] == "Corte 45"]

    def test_bano_dux_7222_corte45_2_4_ml(self):
        r = self._quote([
            {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
            {"description": "Faldón", "largo": 1.2, "alto": 0.1},
        ])
        (c,) = self._corte(r)
        assert c["quantity"] == 2.4               # Dux: CORTE45 2,4

    def test_dinale_dux_7254_corte45_24_76_ml(self):
        r = self._quote([
            {"description": "Mesada", "largo": 0.8, "prof": 0.5, "quantity": 3},
            {"description": "Faldón", "largo": 0.8, "alto": 0.25, "quantity": 3},
            {"description": "Mesada", "largo": 2.02, "prof": 0.5, "quantity": 4},
            {"description": "Faldón", "largo": 2.02, "alto": 0.25, "quantity": 4},
            {"description": "Mesada", "largo": 1.9, "prof": 0.41},
            {"description": "Faldón", "largo": 1.9, "alto": 0.25},
        ])
        (c,) = self._corte(r)
        assert c["quantity"] == 24.76             # Dux: 24,76 = 2 × 12,38

    def test_sin_faldon_no_hay_corte45(self):
        r = self._quote([{"description": "Mesada", "largo": 2.0, "prof": 0.6}])
        assert self._corte(r) == []

    def test_con_inglete_explicito_sigue_cobrando(self):
        r = self._quote(
            [{"description": "Mesada", "largo": 2.0, "prof": 0.6}], frentin=True, frentin_ml=2.0, inglete=True,
        )
        (c,) = self._corte(r)
        assert c["quantity"] == 4.0

    def test_con_la_opcion_apagada_vuelve_a_depender_de_inglete(self, monkeypatch):
        monkeypatch.setattr(
            "app.modules.quote_engine.calculator._corte45_siempre_con_faldon", lambda: False
        )
        r = self._quote([
            {"description": "Mesada baño", "largo": 1.2, "prof": 0.3},
            {"description": "Faldón", "largo": 1.2, "alto": 0.1},
        ])
        assert self._corte(r) == []


class TestFaldonMlDesdeLasPiezas:
    """Dux 7254 (Dinale): los metros del faldón salen de las piezas, no de lo que mande el modelo."""

    PIEZAS = [
        {"description": "Mesada c/faldón h:25cm", "largo": 0.8, "prof": 0.5, "quantity": 3},
        {"description": "Faldón h:25cm", "largo": 0.8, "alto": 0.25, "quantity": 3},
        {"description": "Mesada c/faldón h:25cm", "largo": 2.02, "prof": 0.5, "quantity": 4},
        {"description": "Faldón h:25cm", "largo": 2.02, "alto": 0.25, "quantity": 4},
        {"description": "Mesada c/faldón h:25cm", "largo": 1.9, "prof": 0.41},
        {"description": "Faldón h:25cm", "largo": 1.9, "alto": 0.25},
    ]

    def _q(self, **extra):
        from app.modules.quote_engine.calculator import calculate_quote
        return calculate_quote({
            "client_name": "T", "project": "Dinale", "material": "GRANITO GRIS PERLA 2 ESP",
            "pieces": self.PIEZAS, "localidad": "rosario", "plazo": "40 dias", "colocacion": False, **extra,
        })

    def _mo(self, r, name):
        return [i for i in r["mo_items"] if i["description"] == name]

    def test_el_modelo_manda_4_72_y_se_usan_los_12_38_de_las_piezas(self):
        r = self._q(frentin=True, frentin_ml=4.72, inglete=True)
        (f,) = self._mo(r, "Armado frentín")
        (c,) = self._mo(r, "Corte 45")
        assert f["quantity"] == 12.38 and c["quantity"] == 24.76   # Dux: 12,38 y 24,76
        assert any("no coinciden" in w for w in r.get("warnings", []))

    def test_la_mesada_que_lleva_faldon_no_cuenta_como_faldon(self):
        r = self._q()
        (f,) = self._mo(r, "Armado frentín")
        assert f["quantity"] == 12.38                                # no 24,76 por duplicar

    def test_si_el_modelo_acierta_no_hay_aviso(self):
        r = self._q(frentin=True, frentin_ml=12.38)
        assert not any("no coinciden" in w for w in r.get("warnings", []))

    def test_sin_piezas_de_faldon_se_respeta_lo_declarado(self):
        from app.modules.quote_engine.calculator import calculate_quote
        r = calculate_quote({
            "client_name": "T", "project": "X", "material": "GRANITO GRIS PERLA 2 ESP",
            "pieces": [{"description": "Mesada", "largo": 2.0, "prof": 0.6}],
            "localidad": "rosario", "plazo": "30", "colocacion": False, "frentin": True, "frentin_ml": 2.9,
        })
        (f,) = self._mo(r, "Armado frentín")
        assert f["quantity"] == 2.9
