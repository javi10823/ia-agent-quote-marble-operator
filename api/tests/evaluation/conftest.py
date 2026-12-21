"""
La suite de evaluación es bloqueante: un skip nuevo no puede esconder un caso.

Cualquier test que termine en skip (salvo un xfail declarado) se reporta como
fallo. Antes, 6 casos se salteaban en silencio y nadie lo notaba.
"""
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.skipped and not hasattr(rep, "wasxfail"):
        rep.outcome = "failed"
        rep.longrepr = (
            f"{item.nodeid}: skip no permitido en tests/evaluation. "
            "Corregí el caso o declará un known_issue con motivo y condición de retiro."
        )
