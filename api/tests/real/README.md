# Corridas con el modelo real, con tope duro (PR 6, capa C)

Esto es lo ÚNICO del repo que puede gastar plata en la API de Anthropic. Se lanza a mano, nunca desde pytest ni desde la CI.
`pytest tests` solo recoge `test_guardia.py` y `test_casos_con_cassette.py` (SDK doblado, red cerrada, cero gasto).

## Comandos (desde `api/`)

```bash
python -m tests.real.correr --seco        # casos, costo estimado y estado del mes. Sin clave, sin red, no escribe nada
ANTHROPIC_API_KEY=sk-ant-... python -m tests.real.correr --gastar [--casos C1,C5] [--presupuesto 3] [--sin-metamorficas]
```

Salida: `tests/real/reportes/AAAA-MM-DD-HHMM.{md,json}` (ignorados por git). Códigos: 0 bien, 1 falla real, 2 incompleto/infra, 3 se negó.
**Cada corrida paga la autoriza Javi por escrito.** Modelo: el de `ANTHROPIC_MODEL` o `claude-sonnet-4-6`; con otro (p. ej. Sonnet 5.5) el runner se niega hasta que `_PRECIOS_USD` tenga su tarifa y se agregue a `MODELOS_PERMITIDOS`.

## Protecciones (todas en `guardia.py` / `entorno_real.py`, cada una con su test)

| Protección | Test | Mutante (romper, ver fallar, restaurar) |
|---|---|---|
| clave solo del entorno, con forma `sk-ant-`, con `--gastar`, sin pytest, sin otra `ANTHROPIC_BASE_URL`, modelo con tarifa | `test_se_niega_sin_permiso`, `test_main_se_niega_*` | sacar el chequeo de clave |
| tope por corrida (USD 3), reserva del peor caso | `test_la_tercera_llamada_no_sale`, `test_reserva_justa_en_el_borde_si_entra` | `>` por `>=`; no reservar `max_tokens` |
| tope por caso (12 llamadas / USD 0,60) | `test_tope_por_caso_*` | `>` por `>=` en las llamadas |
| tope mensual USD 15 (archivo común `~/.marble-real/gasto.json`) | `test_mes_casi_gastado_se_niega`, `test_tope_efectivo_*` | ignorar el archivo |
| reservas colgadas de una corrida muerta cuentan como gastadas | `test_reserva_colgada_cuenta_como_gastada` | ignorar `en_vuelo` |
| una sola corrida a la vez (`flock`) | `test_segunda_corrida_se_niega` | sacar el `flock` |
| solo `https://api.anthropic.com:443/v1/messages`; DNS y sockets cerrados; proxy falla cerrado | `test_hosts_ajenos_*`, `test_sockets_y_dns_*`, `test_un_proxy_*` | permitir cualquier host |
| reintentos acotados (2) ante 429/529; 3 seguidos = INFRA; crédito corta al instante | `test_dos_429_*`, `test_429_sin_fin_*`, `test_error_de_credito_*` | quitar a la vez el tope de reintentos y el corte por 3 seguidos (cada uno cubre al otro: sacar uno solo no falla, y es a propósito) |
| pytest no recoge nada que gaste | `test_pytest_solo_recoge_los_tests_de_la_guardia` | agregar un `test_casos.py` / sacar un nombre de `collect_ignore_glob` |
| reportes sin claves | `test_el_reporte_se_escribe_sin_claves` | sacar la redacción |
| briefs sin datos personales | `test_los_briefs_no_traen_datos_personales` | meter un mail en `casos.py` |
| las aserciones del runner miran lo que dicen | `test_casos_con_cassette.py` (cassette roto en memoria) | ver el archivo |

## Casos

C1–C5 y C7 reutilizan los briefs de `tests/golden` (tienen cassette: corren también en la CI con las mismas aserciones).
C6 y B1–B3 (banco anonimizado) no tienen cassette: sus aserciones se confirman con la primera corrida paga. Estados por caso: PASA, FLAKY
(falló y después pasó), FALLA REAL (falló dos veces con base nueva), INCOMPLETO (se agotó presupuesto/llamadas), INFRA (429/crédito).
Fallas críticas (medidas, cantidades, materiales, conceptos cobrables) alertan desde la primera pasada; que el agente pregunte en vez de
calcular es una falla MENOR que se mide aparte (el operador contesta una vez «Seguí con lo confirmado»). Nada compara texto libre.
`casos_meta.py`: metamórficas de solo lectura (orden, separadores, cm/mm, material primero, ×1 vs ×12).

## Skill y corrida semanal (DOCUMENTADOS, NO CREADOS)

- `.claude/skills/marble-real/SKILL.md` haría: `--seco`, mostrar el costo y el estado del mes, esperar el sí escrito de Javi, correr, resumir el reporte.
- Semanal: un `launchd` local en la Mac de Javi (no GitHub Actions: la clave no sale de la Mac), lunes 9 h hora Argentina, con la misma guardia y el mismo archivo mensual.

## Riesgos conocidos fuera de este PR (no se tocaron)

- `api/tests/conftest.py:8-9` usa `os.environ.setdefault`: hereda `ANTHROPIC_API_KEY`/`DATABASE_URL` reales del shell. Correr pytest con claves reales exportadas es peligroso.
- `api/scripts/bench_briefs/run.py:16-35` lee `api/.env` y hace `chdir`: puede gastar con la clave del `.env`. Este runner nunca lee `api/.env`.
