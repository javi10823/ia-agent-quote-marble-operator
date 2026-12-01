"""POST /api/quotes/{id}/read-plans: solo si hay planos en el servidor y todavía no hay cálculo."""
from unittest.mock import patch

import pytest

from app.modules.agent import router as agent_router


def test_plan_files_on_disk_solo_los_que_existen(tmp_path):
    d = tmp_path / "q1" / "sources"
    d.mkdir(parents=True)
    (d / "a.pdf").write_bytes(b"x")
    files = [{"filename": "a.pdf"}, {"filename": "b.pdf"}, {}]
    with patch("app.core.static.OUTPUT_DIR", tmp_path):
        assert agent_router.plan_files_on_disk("q1", files) == [{"filename": "a.pdf"}]
        assert agent_router.plan_files_on_disk("q1", None) == []


class _Q:
    def __init__(self, bd=None, sf=None):
        self.quote_breakdown, self.source_files = bd, sf


class _Res:
    def __init__(self, q):
        self.q = q

    def scalar_one_or_none(self):
        return self.q


class _DB:
    def __init__(self, q):
        self.q = q

    async def execute(self, *_a, **_k):
        return _Res(self.q)


@pytest.mark.asyncio
async def test_codigos_de_error():
    from fastapi import HTTPException

    for q, code in [(None, 404), (_Q(bd={"ok": 1}, sf=[{"filename": "a"}]), 409), (_Q(sf=None), 422)]:
        with pytest.raises(HTTPException) as e:
            await agent_router.read_plans("qx", _DB(q))
        assert e.value.status_code == code
    with patch.object(agent_router, "plan_files_on_disk", return_value=[]):
        with pytest.raises(HTTPException) as e:
            await agent_router.read_plans("qx", _DB(_Q(sf=[{"filename": "a"}])))
        assert e.value.status_code == 410


@pytest.mark.asyncio
async def test_arranca_con_el_primero_y_pasa_el_resto_como_extras():
    agent_router._READING_PLANS.discard("qy")
    files = [{"filename": "cocina.pdf"}, {"filename": "barra.pdf"}, {"filename": "lavadero.pdf"}]
    with patch.object(agent_router, "plan_files_on_disk", return_value=files), \
         patch("app.modules.quote_engine.router._schedule_agent_background_processing") as sched:
        out = await agent_router.read_plans("qy", _DB(_Q(sf=files)))
        assert out == {"started": True, "files": 3}
        args = sched.call_args.args
        assert args[2] == files[0] and args[3] == ["barra.pdf", "lavadero.pdf"]
        again = await agent_router.read_plans("qy", _DB(_Q(sf=files)))
        assert again == {"started": False, "reading": True}
    agent_router._READING_PLANS.discard("qy")
