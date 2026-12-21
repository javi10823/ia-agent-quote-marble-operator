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


def pytest_terminal_summary(terminalreporter):
    """Reporte caso por caso de los importes aprobados (los 34): COINCIDE / CON_EXCEPCION / DIFIERE / FALTANTE."""
    from tests.evaluation import aprobados_motor as M

    if not M.REPORTE:
        return
    f = M.cargar_faltantes()
    lineas = dict(M.REPORTE)
    for x in f["faltantes"] + f["inconsistentes"]:
        lineas[x["id"]] = f'{x["id"]}: FALTANTE — {x["dato_pendiente"]}'
    for x in f["excluidos"]:
        lineas[x["id"]] = f'{x["id"]}: EXCLUIDO — {x["motivo"]}'
    terminalreporter.section("Importes aprobados — caso por caso")
    for k in sorted(lineas):
        terminalreporter.write_line(lineas[k])
    estados = [v.split(": ", 1)[1].split(" ")[0] for v in M.REPORTE.values()]
    terminalreporter.write_line(
        f"verificados: {estados.count('COINCIDE')} COINCIDE, {estados.count('COINCIDE_CON_EXCEPCION')} "
        f"COINCIDE_CON_EXCEPCION, {estados.count('DIFIERE')} DIFIERE; "
        f"{len(f['faltantes']) + len(f['inconsistentes'])} FALTANTE, {len(f['excluidos'])} EXCLUIDO")
