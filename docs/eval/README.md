# Evaluación del agente: las cinco capas (A–E)

Cada número de este archivo lleva una etiqueta: **[medido]** (se midió en este repo o en la CI real, con fecha) o **[estimado]**
(cuenta o hipótesis, sin medir). Nada sin etiqueta. Mediciones del 21/12/2026, Mac de Javi y `gh` en solo lectura.

## Resumen

| Capa | Qué es | Dónde corre | Cuesta | Tiempo |
|---|---|---|---|---|
| A | Golden de punta a punta con cassettes | pytest, CI | USD 0 | 7,5–8,1 s [medido] |
| B | Invariantes y entradas al azar (semilla fija) | pytest, CI (dentro de la suite vieja) | USD 0 | parte de ~63 s [medido] |
| C | Modelo real, semanal, con tope duro | a mano, Mac de Javi | ~USD 1,27 por corrida [estimado, `--seco`] | ver C |
| D | Smoke de producción, solo lectura | a mano, nunca CI | USD 0 | no medido (≤ 25 pedidos) |
| E | Gate del PR | GitHub Actions | USD 0 [estimado: repo público] | Backend 2 m 49 s [medido] |

## Cómo se corre cada una (desde `api/`)

Variables mínimas para correr pytest sin tocar nada real (ver «Riesgos conocidos»):
`DATABASE_URL="sqlite+aiosqlite://" SECRET_KEY=x GOOGLE_DRIVE_FOLDER_ID=x APP_ENV=test ANTHROPIC_API_KEY=x`.

**A. Golden** — el recorrido del operador por la API real; lo único falso es el modelo (cassette escrito a mano), con esperados derivados a mano.
```bash
python -m pytest tests/golden tests/evaluation -p no:cacheprovider -q      # 455 pasan, 1 xfail [medido]
```
Incluye `tests/evaluation` (34 ejemplos validados + importes históricos aprobados por el dueño): 1,4 s [medido]. `tests/golden` ×10: 103 pasan las 10 veces, 0 flaky [medido]; evaluation ×10: 0 flaky [medido].

**B. Invariantes y fuzzing** — `tests/test_invariantes_calculo.py`, `test_invariantes_opciones.py`, `test_validadores_sinteticos.py`: `random.Random` con semilla fija (sin hypothesis). También las metamórficas de cotas (`scripts/cotas_metamorficas.py`, a mano, necesita el banco `bench-planos/`).
```bash
python -m pytest tests -p no:cacheprovider --ignore=tests/evaluation --ignore=tests/golden --ignore=tests/test_pdf_snapshots.py -q   # 4073 pasan, 104 omitidos [medido]
```
Suite vieja: 63,5 / 64,0 / ~62 s en tres corridas locales; 72 s en la corrida de línea base de este PR [medido]. El test más lento ronda 3 s: ninguno domina [medido].

**C. Modelo real** — única capa que gasta plata. Detalle y protecciones en `api/tests/real/README.md`.
```bash
python -m tests.real.correr --seco        # casos, costo estimado y estado del mes; sin clave ni red
ANTHROPIC_API_KEY=... python -m tests.real.correr --gastar [--casos C1,C5] [--presupuesto 3]   # cada corrida la autoriza Javi por escrito
```
Costo: USD 1,27 por corrida, 2,54 con reintentos [estimado, `--seco`]. Semanal = 4–5 corridas/mes = USD 5,08–6,35 [estimado]; el tope mensual duro es USD 15, que sale a 12–15 corridas [estimado]. El registro `~/.marble-real/gasto.json` ya marca USD 1,48 gastados en 2026-12 [medido]. La tarea semanal está documentada, **no creada**. Tiempo de una corrida real: no medido.

**D. Smoke de producción de solo lectura** — `api/scripts/smoke_produccion.py`. Solo GET por construcción, un host, tope 25 pedidos, timeout 10 s, token solo de `MARBLE_SMOKE_TOKEN` (nunca impreso, nunca usuario/contraseña).
```bash
python scripts/smoke_produccion.py --seco                                    # plan, sin token, sin red, sin sockets
MARBLE_SMOKE_TOKEN=<jwt> python scripts/smoke_produccion.py                  # lista + /pedido de los primeros presupuestos
MARBLE_SMOKE_TOKEN=<jwt> python scripts/smoke_produccion.py --incluir-calculo  # además /calculation (ESCRIBE la marca del vigía)
```
Códigos: 0 bien · 1 invariante roto · 2 infraestructura · 3 se negó. Chequea: estado válido, totales `None` o finitos ≥ 0, enviado con localidad (advertencia, no falla: la regla la decide el dueño), enviado sin `calculo_desactualizado` si `/pedido` lo expone (hoy `armar_pedido` no lo expone: el chequeo queda armado pero sin efecto), y con `--incluir-calculo`: plazo no vacío, totales parseables y no menores que sus líneas de MO + flete [hipótesis de coherencia, a confirmar con una corrida real]. Tests: `tests/test_smoke_produccion.py` (`httpx.MockTransport`, sin red). **Este PR no lo ejecutó contra ningún host.** El host (`HOST_PERMITIDO`, constante en el script) sale de `web/.env.example` y `web/README.md`: que sea la producción actual es una hipótesis hasta que el dueño lo confirme.

**E. Gate del PR** — `.github/workflows/ci.yml` (job Backend: suite vieja, golden, evaluation; `--durations=15` y `--durations=10` muestran los más lentos), `e2e-backend-real` (Playwright contra la API real con cassettes, no medido, 3–4 min [estimado]) y `web-ci.yml` (`e2e-tests`, Playwright contra mocks).
Medido en la CI real: Backend en main 2 m 49 s (pip 14 s con caché, suite vieja 2 m 22 s = 2,3× lo local); con golden + evaluation ≈ 3 m 10 s [estimado]. Web `e2e-tests`: 7,3–9,1 min en 5 corridas, 1 flaky salvado por reintento (`despiece.spec.ts:256`) [medido]; **no cumple «CI < 5 min» para PRs que tocan `web/`**. CI Backend 60/60 y Web 40/40 verdes [medido]. Gasto de CI: USD 0 [estimado: repo público].
Este PR parte `e2e-tests` en dos mitades (`--shard=1/2`, `2/2`, `workers:1` cada una; objetivo ≈ 4,5 min [estimado]). **No verificado**: se verifica con corridas reales del PR. Riesgos: (1) con `fullyParallel: true` Playwright puede separar los tests de un mismo archivo entre mitades; si algún spec depende del orden o del estado del store de mocks de un test anterior, aparecerá como falla solo en CI (mitigación de una línea: `fullyParallel: !process.env.CI`, que con `workers:1` no debería cambiar el orden de ejecución [hipótesis]); (2) los jobs pasan a llamarse `e2e-tests (1/2)` y `e2e-tests (2/2)`: si hay un check obligatorio con el nombre viejo, hay que actualizarlo. No se pasó a `workers:2` (los specs comparten el store de mocks y `reset-pdf-store` [hipótesis]). No se recomienda selección de tests por archivos: golden + evaluation + real ≈ 11 s locales [medido].

## Cuándo agregar un caso

Solo ante (a) un bug real ocurrido o (b) un riesgo nuevo, y con una referencia aprobada por el dueño (presupuesto emitido, regla de `api/rules/` o cuenta hecha a mano). El caso se agrega **en rojo, antes del arreglo**: se ve fallar por la razón correcta, y recién entonces se arregla. Un caso sin referencia aprobada no entra; un esperado nunca se copia de la salida del sistema.
Cada test nuevo lleva su mutante: romper el código, ver que falla, restaurar y confirmar `git diff --quiet`.

## Riesgos conocidos (no se tocaron en este PR)

- `api/tests/conftest.py:8-9` usa `os.environ.setdefault`: hereda `ANTHROPIC_API_KEY` y `DATABASE_URL` reales del shell. Correr pytest con claves reales exportadas es peligroso; usar siempre las variables de arriba.
- `api/scripts/bench_briefs/run.py` lee `api/.env`, hace `chdir` y puede gastar con la clave de ese archivo. El runner de la capa C nunca lee `api/.env`.
- `api/tests/test_pdf_snapshots.py` necesita `syrupy` (está en `requirements.txt` y corre en la CI); en el venv local falta y da 2 errores de colección [medido]. La línea base local lo ignora.

## Hallazgo: dos GET que escriben

- `GET /api/quotes/{id}` (`agent/router.py:961`, commit en la línea 1001) hace `await db.commit()`: completa `client_name`, teléfono y mail de forma diferida. Por eso el smoke no lo pide y la lista blanca lo rechaza.
- `GET /api/quotes/{id}/calculation` llama a `refrescar_marca` (`quote_engine/vigia.py:246`), que hace `UPDATE quotes SET vigia=…` y `commit`. Por eso el smoke solo lo pide con `--incluir-calculo`.
- `/health` y `/api/quotes/{id}/pedido` solo leen (`_familia_del_pedido` y `armar_pedido` no escriben).

Si estos GET deben escribir o no es decisión del dueño; este PR no los cambió.
