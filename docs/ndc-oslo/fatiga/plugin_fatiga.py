"""Plugin de pytest (solo medición): registra cada llamada a vigia.alertas_despiece y qué alertas devolvió.
No cambia ningún resultado. Salida: FATIGA_OUT (json)."""
import json, os, collections
import pytest

_reg = []
_actual = {"id": None}

def pytest_configure(config):
    from app.modules.quote_engine import vigia
    orig = vigia.alertas_despiece
    def espia(dual_read, material, es_edificio, cfg=None):
        out = orig(dual_read, material, es_edificio, cfg)
        _reg.append({"test": _actual["id"], "n": len(out), "codigos": [a["codigo"] for a in out],
                     "textos": [a["texto"] for a in out], "edificio": bool(es_edificio)})
        return out
    vigia.alertas_despiece = espia

@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    _actual["id"] = item.nodeid

def pytest_sessionfinish(session):
    cuenta = collections.Counter(c for r in _reg for c in r["codigos"])
    tests = collections.defaultdict(set)
    for r in _reg:
        for c in set(r["codigos"]):
            tests[c].add(r["test"])
    res = {"llamadas": len(_reg), "llamadas_con_alerta": sum(1 for r in _reg if r["n"]),
           "alertas_por_codigo": dict(cuenta), "tests_distintos_por_codigo": {k: len(v) for k, v in tests.items()},
           "ejemplos": {c: sorted(t)[:6] for c, t in tests.items()}}
    open(os.environ["FATIGA_OUT"], "w").write(json.dumps(res, ensure_ascii=False, indent=1))
