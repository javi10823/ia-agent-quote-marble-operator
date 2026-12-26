# Rama `feat/emision-anomalias-confirmar` — qué cambió y con qué evidencia

Base: `d87d8ee2` (+ docs de la etapa 1). Sin llamadas al LLM. Sin merge ni push. No se tocó `feat/pr7-ampliar-riesgo`.

## Qué cambia en el comportamiento
| Antes (baseline `d87d8ee2`) | Después |
|---|---|
| El vigía solo avisaba; 24 m se emitía con 3 avisos visibles | Cada alerta tiene `severidad` (`info`/`confirmar`) y `clave`. `LARGO_PIEZA` y `PLACA` son `confirmar`: **no se emite** hasta que el operador las confirme (`POST /quotes/{id}/anomalias/confirmar`). `AMBIENTE_M2`, `PROFUNDIDAD`, `PRECIO_CATALOGO` siguen informativas |
| 5 vías de emisión con 2 reglas distintas (`_errores_para_emitir` vs `validate_despiece` directo) | Una sola compuerta, `validate_emision` (`validation_tool.py`), usada por estado, validar, regenerar, generar y las 2 validaciones del chat |
| `update_quote status=sent` saltaba la compuerta (H5) | Pasa por la misma compuerta; devuelve `ok:false` y el estado no cambia |
| — | La confirmación vale solo para esa pieza y ese valor; si la medida cambia, hay que confirmar de nuevo. Queda auditada (`quote.anomalia_confirmada`) |

Configurable: `vigia.severidad.<CODIGO>` en la config (valores `info`/`confirmar`), más los rangos que ya existían (`vigia.ambientes.*.largo_max`, placa). Con `vigia.activo=false` no se bloquea nada.

## Fatiga de alertas (medido antes de decidir qué bloquea)
Se registró cada llamada a `alertas_despiece` mientras corrían las suites (`fatiga/plugin_fatiga.py`, solo mide).
- **Casos legítimos (golden + evaluación, 31 llamadas):** 3 con alerta, todas `AMBIENTE_M2`. **`LARGO_PIEZA` y `PLACA`: 0.** Por eso esas dos pasan a `confirmar` y `AMBIENTE_M2` queda `info`.
- **Suite completa (104 llamadas):** `LARGO_PIEZA` 16 y `PLACA` 6, **todas en tests propios del vigía** (`test_vigia*.py`), que son casos de medidas raras a propósito.
- Límite: el corpus legítimo es chico (31 llamadas); no es una medición de producción. **Recomendación:** antes de dejar `confirmar` en producción, mirar la marca «Revisar» (`quotes.vigia`) de presupuestos reales de un par de semanas y ajustar `largo_max` o la severidad desde Configuración.

## Regresiones (mismos comandos que el baseline)
| Suite | Antes | Después |
|---|---|---|
| `pytest tests` (sin evaluation/golden/pdf/real) | 4.113 tests · 4.009 pasan · 104 saltados · 0 fallan | 4.132 tests · **4.028 pasan** (+19 nuevos) · 104 saltados · 0 fallan |
| `tests/golden tests/evaluation` | 442 pasan · 1 xfail | 442 pasan · 1 xfail (igual) |
| `tests/real` (cassette) | 50 pasan | 50 pasan |
| Experimentos de la etapa 1 | 52 pasan · 7 xfail | 52 pasan · 7 xfail (4 expectativas actualizadas, ver abajo) |

Tests nuevos: `api/tests/test_emision_anomalias.py` (19). Expectativas escritas a mano. **Mutantes** (se rompió el código, el test falló, se restauró): `_errores_para_emitir` sin vigía (4 fallan), `/generate` sin vigía (1), H5 sin compuerta (2), ignorar confirmaciones (5), bloquear también las `info` (7).

## Experimentos: antes vs después (`baseline/resultados_antes/` vs `experimentos/resultados/`)
| Escenario | Antes | Después |
|---|---|---|
| C 24 m con despiece guardado | emite (200) | **422**; tras confirmar, 200 |
| E 240 cm / 2400 mm como metros, con despiece | emite | **422** |
| C con marca UNANCHORED (plano) | emite | **422** |
| G confianza 0,3 / DUDOSO | emite | emite (informativa a propósito) |
| D 2,20 vs 2,40 · F contradicción plano-texto | emite | **emite igual**: no es detectable por plausibilidad |
| C/E sin despiece (camino sin tarjeta, capa 1 y capa 4) | emite | **emite igual** (xfail estricto siguen): el vigía necesita el despiece. Ver REMEDIACION H6 |
| 5c `update_quote status=sent` con error crítico | `ok`, estado SENT | `ok:false`, estado DRAFT |

## Qué NO se hizo (a propósito)
- Pantalla para confirmar (la API ya devuelve `severidad` y `clave` en las alertas de `/pieces` y `/calculation`).
- Campos de `vigia.severidad` en la pantalla de Configuración (hoy se edita en la config).
- El resto de los hallazgos de la auditoría: ver `REMEDIACION.md`.
