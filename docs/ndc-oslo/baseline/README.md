# Baseline (antes de cualquier cambio)
- Commit: ver `commit.txt` (d87d8ee2…, rama de trabajo `research/ndc-oslo-etapa1` sobre `feat/pr6-modelo-real`).
- `suite_principal.*`: `pytest tests --ignore=tests/evaluation --ignore=tests/golden --ignore=tests/test_pdf_snapshots.py --ignore=tests/real` → 4113 tests: 4009 passed, 104 skipped, 0 failed (58 s).
- `golden_evaluation.*`: `pytest tests/golden tests/evaluation` → 443 tests: 442 passed, 1 xfailed, 0 failed.
- `tests/real` (cassette, sin gasto): 50 passed (corrida aparte, salida no guardada; repetir con `pytest tests/real -q`).
- `cobertura_validadores.txt`: cobertura de líneas SOLO sobre un subconjunto de 77 tests (test_validation*, test_validator_*, test_emision_bloqueada), no sobre la suite completa.
