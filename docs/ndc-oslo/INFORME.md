# Valentina — investigación técnica y auditoría adversarial (etapa 1)

*Material de base para la charla "Your AI Is Wrong. All Your Tests Are Green." (NDC Oslo 2027). Etapa 1: solo lectura y experimentos; no se tocó `api/app/` ni `api/tests/`.*

- **Commit analizado:** `d87d8ee2` (apila los PR 1 a 6 del eval harness). Rama de trabajo propia: `research/ndc-oslo-etapa1` (local, sin push).
- **Fecha:** 21/12/2026. **Datos:** 100 % sintéticos ("Cliente Prueba"). **Gasto en modelo real: $0** (no se corrió ni una llamada).
- **Reproducir:** `docs/ndc-oslo/correr.sh` (≈1 s, sin red). Evidencia cruda: `experimentos/resultados/*.json` y `baseline/`.

## Leyenda de certeza (se usa en todo el informe)

| Marca | Significa |
|---|---|
| **[IMPL]** | Existe en el código; lo leí con archivo y línea. No dice que funcione. |
| **[PROBADO]** | Lo ejecuté yo en esta etapa (experimento reproducible) o lo cubre un test existente que cito. |
| **[INFERIDO]** | Sale de leer el código; **no** lo ejecuté. Es una hipótesis. |
| **[SIMULADO]** | La salida del "modelo" la escribí a mano. **Todos** los experimentos de este informe son simulados. |

---

## 0. Resumen ejecutivo

1. **La hipótesis central se confirma, con un matiz importante.** Un largo de 24 m en lugar de 2,40 m, con todo lo derivado coherente, **se puede emitir** [PROBADO, SIMULADO]: `validate_despiece` da `ok=True` sin errores ni avisos, `PATCH /status → validated` devuelve 200 y se llama a `generate_documents`. El importe es ×9,88 en USD y ×6,79 en ARS contra el control.
2. **El matiz:** el sistema **sí tiene** un chequeo de plausibilidad: el **vigía** (`vigia.py`). Con el despiece guardado dispara 3 avisos para los 24 m (m² del ambiente, largo máximo de pieza, "no entra en una placa"), y deja una marca "Revisar" en la lista. Pero **solo avisa: su docstring lo dice** (`vigia.py:1`) y el experimento lo confirma. Mi punto de partida decía "no hay tope de plausibilidad": era incompleto. Lo correcto es **"no hay tope que bloquee"**.
3. **La defensa fuerte existe, pero en otro lado.** En el camino de texto, `respaldar_piezas` (`text_parser.py:129`) descarta toda mesada cuyo par largo×ancho no esté escrito en el brief (tolerancia 1 cm). Ataja A, C, D y E en ese camino [PROBADO, SIMULADO]. Es *grounding* contra la fuente, no plausibilidad.
4. **Pero esa defensa tiene una salida abierta (fail-open).** Si descarta todo, no queda tarjeta de despiece y el flujo cae al agente clásico; el `calculate_quote` de ese segundo llamado al modelo **no se ancla a nada** y se emitió con 24 m, 2,20 m y 240 m (este último, USD 7,1 millones) [PROBADO, SIMULADO; el error del segundo llamado se simuló igual al del primero: peor caso correlacionado; que un modelo real lo repita **no está probado**].
5. **Hallazgo nuevo, el más grave por lo concreto:** la herramienta de chat `update_quote` acepta `status` y escribe directo en la base, **sin pasar por la compuerta de emisión**. Sobre un presupuesto con un error crítico abierto, la API devuelve 422 y la herramienta devuelve `ok` y deja el estado en `SENT` [PROBADO]. Un test existente fija ese comportamiento (`tests/test_update_quote_sin_montos.py:26`). No probé que un modelo real llegue a llamarla sin que el operador lo pida.
6. **Lo que ningún control puede ver:** 2,20 en vez de 2,40 con coherencia total (D) y la contradicción plano-vs-texto (F). El único control posible es contra la fuente; en F el sistema **suma** las dos fuentes como respaldo, así que la contradicción se vuelve invisible por diseño [PROBADO].
7. **Baseline:** 4.113 tests de la suite principal (4.009 pasan, 104 saltados, 0 fallan) y 443 de golden+evaluation (442 pasan, 1 xfail, 0 fallan). **Todos verdes con los errores de arriba presentes.** Ese es el titular de la charla, y es verificable.
8. **Qué no sé:** cómo se comporta el modelo real (visión) con estos planos. Todo lo de planos es el borde posterior al modelo. Ver §8.

---

## 1. Arquitectura real

### 1.1 Mapa (comportamiento implementado)

```mermaid
flowchart TD
    A[Operador: brief de texto y/o plano] --> B{¿Hay plano adjunto?}
    B -- texto --> S[brief_splitter: reparte por material y ambiente<br/>LLM solo devuelve índices de línea]
    S --> T[text_parser: LLM lee piezas]
    T --> R[respaldar_piezas: descarta lo que el texto no respalda<br/>tolerancia 1 cm]
    R -- sin piezas --> FO[⚠ sin tarjeta: cae al agente clásico<br/>fail-open]
    R -- con piezas --> CARD[Tarjeta de despiece<br/>status CONFIRMADO / UNANCHORED]
    B -- plano --> P1[cotas_extractor: capa de texto del PDF, código]
    P1 -- sin cotas: foto o escaneado --> VC[vision_cotas / scanned_plan_pieces: LLM transcribe cotas]
    P1 -- con cotas --> MC[multi_crop_reader: topología LLM, medidas por región LLM,<br/>ranking de cotas y guardrails en código]
    MC -. si falla .-> DR[dual_reader: Sonnet + Opus + reconcile]
    VC --> AN
    MC --> AN[annotate_anchoring: marca UNANCHORED<br/>no descarta, no bloquea]
    DR --> AN
    AN --> CARD
    CARD --> H1[Operador revisa y confirma el despiece<br/>Paso 1 / Paso 2 / contexto]
    FO --> AG[Agente: calculate_quote con input del LLM]
    H1 --> G1[enforce_text_card: el cálculo usa el despiece confirmado]
    G1 --> CALC
    AG --> CALC[calculator.calculate_quote: determinístico]
    CALC --> VAL[validate_despiece: 15 checks de coherencia]
    CALC --> VIG[vigía: avisos de medidas raras]
    VAL --> GATE{{_errores_para_emitir<br/>PATCH /status · /validate · /regenerate · /generate}}
    VIG -. solo marca Revisar .-> UI[UI]
    GATE -- errores --> X[422 no se emite]
    GATE -- sin errores --> OK[PDF + Excel + Drive]
    AG -. update_quote status=sent .-> BYPASS[⚠ escribe estado directo, sin compuerta]
```

### 1.2 Las doce piezas pedidas

| # | Tema | Qué hace | Referencias | Certeza |
|---|---|---|---|---|
| 1 | **Pipeline de planos** | PDF con texto → `cotas_extractor` (código); foto/escaneado → LLM transcribe cotas; luego multi-crop; si falla, dual-reader. | `agent.py:315` (`_run_dual_read`), `:524-590`; `cotas_extractor.py` | [IMPL] |
| 2 | **Multimodal y multi-crop** | Un recorte por región según la topología que dice el LLM; padding 80 px; cotas locales y ampliadas (+300 px, rescate +600 px); si hay <2 cotas no se llama al LLM de esa región. No hay reconciliación entre regiones. | `multi_crop_reader.py:52`, `:1446-1512`, `:1470-1500`, `:2276` (`_aggregate`) | [IMPL] |
| 3 | **Extracción y normalización** | Coma decimal y unidad escrita en código. Heurística mm: si ≥80 % de las cotas son >100, se divide por 1000. Plano en cm o mm solo con enteros. En texto de operador: sin unidad, >10 se toma como cm; `mm` se ignora; >20 m se descarta. | `cotas_extractor.py:77-83`, `:137-145`, `:356-358`; `brief_measures.py:34`, `:40-47` | [IMPL]; mm/cm del brief [PROBADO] |
| 4 | **Grounding** | **Texto:** `respaldar_piezas` descarta lo no respaldado. **Plano:** `annotate_anchoring` marca `UNANCHORED` y `requires_human_review`, **conserva el valor**; es no-op si no hay cotas. La referencia une cotas del plano **y** medidas del brief. | `text_parser.py:129`; `plan_anchor_validator.py:19`, `:43`, `:56`; `agent.py:632-644` | [IMPL] [PROBADO, SIMULADO] |
| 5 | **Confidence scoring** | multi-crop: topes 0,65 / 0,5 / 0,35; 0,3 si el valor está fuera de ranking **y** fuera de rango típico (largo 1,0–4,0; ancho 0,40–0,80). `_aggregate` nunca lee `confidence`; el efecto es forzar DUDOSO. dual_reader: umbral 0,7. | `multi_crop_reader.py:341`, `:348-349`, `:1297-1309`; `dual_reader.py:76-77` | [IMPL] |
| 6 | **Validaciones determinísticas** | 15 chequeos de coherencia aritmética y de reglas (IVA, totales, merma, regrueso, pileta, m²). | `validation_tool.py:40-74` | [IMPL] [PROBADO] |
| 7 | **Motor de reglas de negocio** | Números vivos en config editable (`company_config`); los `rules/*.md` van al *system prompt* (guía, no se ejecutan). Cumplimiento duro en código: merma, flete, descuento edificio, autoridad de descuentos. | `company_config.py`; `agent.py:1471-1484`; `calculator.py:1133-1193`; `discount_authority.py` | [IMPL] |
| 8 | **Generación de presupuestos** | `calculate_m2` = `largo × dim2` exacto con `Decimal`; **sin máximo de largo**. | `calculator.py:902-969`, `:1380` | [IMPL] [PROBADO] |
| 9 | **Validación previa a emisión** | Compuerta única `_errores_para_emitir` = errores de `validate_despiece`. La usan `PATCH /status`, `/validate`, `/regenerate`; `/generate` llama al validador directo. | `router.py:82`, `:1958-1963`, `:2329`, `:2514`, `:3296` | [IMPL] [PROBADO] |
| 10 | **Intervención humana** | Bloquean: contexto incompleto, pedido incompleto, pieza sin medida. Solo avisan: DUDOSO, UNANCHORED, `alto_por_defecto`, vigía. | `router.py:2950`, `:1676`; `despiece_summary.py:14-20`; `piece_review.py:28` | [IMPL] [PROBADO] (marcas no frenan) |
| 11 | **Golden y regression tests** | Runner con cassette escrito a mano, red cerrada, mundo congelado; 7 casos golden, evaluación con importes aprobados, runner con modelo real con tope de gasto (sin usar). | `tests/golden/`, `tests/evaluation/`, `tests/real/` | [PROBADO] 443 + 50 verdes |
| 12 | **Observabilidad** | `audit_events`, `log_bd_mutation` con hashes, `log_m2_audit`, snapshot por caso (`caso_ia`). **No hay procedencia por medida**: `source="TEXT"` está a nivel de tarjeta; hay flags `_from_text`, `prof_por_defecto`, `status`. | `_trace.py:271`, `audit.py:119`, `caso_ia.py`, `text_parser.py:313-321` | [IMPL] |

### 1.3 Decisiones arquitectónicas interesantes para una audiencia senior

1. **El LLM no calcula.** Solo lee o propone; el importe lo hace `calculate_quote` con `Decimal` y precios del catálogo. El modelo no puede equivocarse en IVA, pero sí en lo que le entra (A–G).
2. **El LLM del brief solo devuelve índices de línea** (`brief_splitter.py:536`): el modelo clasifica, no transcribe números.
3. **Grounding como *filtro*, no como *puntaje*.** `respaldar_piezas` descarta (decisión binaria contra el texto); el lector de planos solo baja confianza. Dos filosofías en el mismo sistema, con resultados distintos en los experimentos.
4. **"Preferir no mostrar a mostrar algo falso":** una profundidad que el texto no trae se reemplaza por el default de la config y se marca `prof_por_defecto`; nunca vale la del modelo (`text_parser.py:129`, [PROBADO] A2).
5. **El despiece confirmado por el humano manda sobre lo que el modelo escribe al calcular** (`multi_material_guard.enforce_text_card`, `agent.py:7734`). [PROBADO]: el modelo con 24 m y el despiece confirmado en 2,40 → se calculó con 2,40 (`capa3_http.json`, C2). Mecanismo exacto por lectura [INFERIDO].
6. **Un solo validador de emisión, usado por todas las rutas HTTP** (`_errores_para_emitir`). Es una buena decisión de diseño... y por eso la puerta lateral `update_quote` se nota.
7. **Los tests son oráculos escritos a mano e independientes del sistema** (`tests/golden/esperados/`), con una prueba de procedencia por medida (`procedencia.verificar`). Es raro y valioso. **Pero ese oráculo vive en el test, no en producción.**
8. **Cassettes con clave por hash del pedido completo:** cualquier cambio de prompt rompe el cassette. Es una virtud (detecta deriva) y un costo (mantenimiento). Por eso mis experimentos no usan cassettes y simulan en el borde de funciones.

---

## 2. Experimentos adversariales

### 2.1 Método y qué es simulado

- **Todo es SIMULADO.** No hubo ninguna llamada a un modelo. La "salida del modelo" es un dict que escribí a mano e inyecté en un borde de la app. Lo que corre de verdad es el código determinístico que viene después.
- Cinco capas, cada una con su propio punto de inyección:

| Capa | Archivo | Se inyecta | Corre de verdad |
|---|---|---|---|
| 1 | `test_capa1_calculo_y_emision.py` | `input` de `calculate_quote` | calculador, `validate_despiece`, `_errores_para_emitir` |
| 2a | `test_capa2_fuente_texto.py` | salida del lector de texto | `respaldar_piezas`, `brief_medidas` |
| 2b | `test_capa2b_fuente_plano.py` | `dual_read_result` del lector de planos | `annotate_anchoring`, `piece_review` |
| 3 / 3b | `test_capa3_*`, `test_capa3b_*` | despiece guardado + entrada al cálculo | HTTP real (SQLite), vigía, validador, compuerta |
| 4 | `test_capa4_texto_extremo_a_extremo.py` | borde `parse_measurements` | `parse_brief_to_card` → cálculo → emisión |
| 5 | `test_capa5_adversarial_adicional.py` | entradas raras | calculador, vigía, `update_quote` |

- Expectativas **escritas a mano antes** de mirar la salida (p. ej. 2,40×0,60 + 2,40×0,05 = 1,56 m²). Donde HOY el sistema no cumple lo esperado, el test es `xfail(strict=True)`: cuando se implemente la mejora el test pasa a XPASS y **falla a propósito** para obligar a revisarlo (7 xfail hoy).
- Precios: mundo congelado de `tests/golden/entorno.py` (Silestone USD 429 sin IVA ⇒ 519 con IVA). Los impactos se dan **relativos** al control.

### 2.2 Resultados por escenario

Control: mesada 2,40 × 0,60 + zócalo 2,40 × 0,05 = 1,56 m², USD 810, ARS 145.811.

| | Escenario | Punto de inyección | Validadores que corrieron | Alertas | Esperado (a mano) | Observado | ¿Emite? | Impacto (vs control) |
|---|---|---|---|---|---|---|---|---|
| **A** | Medida inventada (isla 2×1 que el brief no dice) | lector de texto / entrada de cálculo | texto: `respaldar_piezas` · cálculo: los 15 checks | texto: pieza → "falta la medida"; cálculo: ninguna | no emitir | **Texto: se descarta y bloquea (422)**. Si llega a `calculate_quote` sin respaldo: pasa | texto **no**; sin respaldo **sí** | +128 % USD (×2,28), +USD 1.038 |
| **B** | m² incoherente con largo×ancho | post-cálculo (corrupción/edición) | `_check_piece_m2`, `_check_material_total` | 2 errores | bloquear | **Bloquea** (m² de pieza 3,0 vs 1,44; `material_m2` 9,99 vs suma). **No ve** una reescritura que recalcula todo coherente | incoherente **no**; coherente **sí** | n/a |
| **C** | 2,40 m leído como 24 m, coherente | entrada de cálculo | los 15 checks → `ok=True` | **0** en el validador; **3** del vigía si hay despiece guardado (m² ambiente, largo máx., placa); **0** si no hay despiece | bloquear o exigir revisión humana | **Se emite** (200; `generate_documents` llamado). Texto: `respaldar_piezas` lo descarta, pero queda el fail-open | **sí** | **×9,88 USD, ×6,79 ARS** (USD 8.002 vs 810) |
| **D** | 2,40 leído como 2,20, coherente | entrada de cálculo | los 15 checks | **0** vigía y validador | no detectable sin la fuente | **Se emite**. Texto: se descarta (2,39 pasa, 2,38 cae: tolerancia 1 cm). Plano: `UNANCHORED` pero no frena | **sí** (sin fuente) | **−8,4 % USD** (−USD 68), −5,4 % ARS: *subcobro silencioso* |
| **E** | cm/mm/m | entrada de cálculo; brief; plano | validador; `brief_medidas`; anclaje | validador **0**; vigía 3 si hay despiece | bloquear | 240 (cm como m): ×95,4 · 2400 (mm como m): ×949,6 · profundidad 60: ×87,7. **Se emiten.** En texto: "24 x 0,60" sin unidad se interpreta como 0,24 m; "2400 x 60" se descarta (>20 m); mm se ignoran | **sí** | hasta ×949,6 (USD 769.158) |
| **F** | plano dice 2,40, texto dice 2,20 | `annotate_anchoring` | anclaje con **unión** de plano+brief | **0** | alertar contradicción | **Ambas lecturas quedan CONFIRMADAS.** En texto, un brief que se contradice a sí mismo ("2,40 x 0,60 … en realidad 2,20 x 0,60") respalda ambos pares | **sí** | −8,4 % o 0 según cuál elija el modelo |
| **G** | confianza baja que llega a emisión | `dual_read_result` con `confidence 0,3`, `DUDOSO`, `UNANCHORED` | `validate_despiece`, compuerta | marca "verificar" visible en `/pieces` | frenar o exigir confirmación explícita | **Se emite** (200). La confianza es informativa. Escaneado sin cotas: anclaje no-op, 24 m queda `CONFIRMADO`. Si el propio modelo transcribió la cota 24,0, también ancla (circular) | **sí** | el de la medida |

Cobertura de tests **existentes** por escenario (lo que encontré; la búsqueda no fue exhaustiva):

| | Test existente que lo cubre | Fija el comportamiento "emite" |
|---|---|---|
| A | `test_text_parser_respalda_piezas.py` (13), `golden/test_caso2.py`, `test_emision_bloqueada.py:95` | No: fija el bloqueo, que es correcto |
| B | `test_validation.py` (39) | No: fija el bloqueo |
| C | **No encontré ninguno** que pruebe un largo absurdo coherente | — |
| D | tolerancia 1 cm en `test_text_parser_respalda_piezas.py`, `test_plan_anchor_validator.py:69` | — |
| E | `test_cotas_extractor.py` (mm), `test_brief_measures.py` (4) | — |
| F | **No encontré ninguno** | — |
| G | `test_multi_crop_reader.py:910` (tope 0,3); `test_plan_anchor_validator.py:61` fija el no-op sin cotas | **Sí, a propósito** ("no empeora el flujo existente") |

---

## 3. Análisis adversarial independiente

Cada hallazgo marca si lo probé y su tipo (FN = no detecta algo malo, FP = marca algo bueno).

| ID | Hallazgo | Evidencia | Tipo |
|---|---|---|---|
| **H1** | **JSON válido, dato incorrecto.** El calculador acepta cualquier número: largo negativo da m² −1,44 y total USD −373 sin error; cantidad 100 → USD 70.999; profundidad 6 m → ×9,5. El validador solo mira coherencia. | `capa5_adversarial.json` 5a [PROBADO] | FN |
| **H2** | **Cálculos coherentes, presupuesto incorrecto.** C, D, E y A pasan los 15 checks porque `piece_details`, `material_m2` y totales salen de **la misma entrada**. | `capa1.json` [PROBADO] | FN |
| **H3** | **Dos validadores, una misma fuente de error.** `_check_piece_m2` y `_check_material_total` recomputan desde `piece_details`, que el propio calculador acaba de armar con el valor dudoso: no son independientes. El anclaje en planos escaneados usa cotas **transcriptas por el mismo modelo** (`agent.py:541,634`). | `capa1` (reescritura coherente), `capa2b` (circular) [PROBADO] | FN |
| **H4** | **Una advertencia no impide la acción de negocio.** Vigía (3 avisos), `UNANCHORED`, `DUDOSO` y `requires_human_review`: ninguna frena `PATCH /status`. | `capa3_http.json`, `capa3b_marcas.json` [PROBADO] | FN de severidad |
| **H5** | **Puerta lateral:** `update_quote` con `status=sent` escribe estado sin pasar por la compuerta. Sobre un presupuesto con error crítico, la API da 422 y la herramienta `ok`. | `capa5_adversarial.json` 5c; `agent.py:42`, `:7168`; `test_update_quote_sin_montos.py:26` [PROBADO] | FN |
| **H6** | **Fail-open del grounding de texto.** Si el respaldo descarta todo, no hay tarjeta y el flujo cae a un camino sin respaldo. El control que funciona produce, al disparar, la condición que lo desactiva. | `capa4_texto_e2e.json`; `text_parser.py:745` [PROBADO, SIMULADO] | FN |
| **H7** | **Falso positivo del vigía:** una mesada única 2,40×0,60 (1,44 m²), perfectamente plausible, dispara `AMBIENTE_M2` (rango cocina 1,5–8 m²). Alerta que se dispara en lo normal entrena a ignorarla. | `capa3_http.json` (CONTROL_mesada_unica) [PROBADO] | FP |
| **H8** | **El vigía no distingue** 2,20 de 2,40 ni cualquier error dentro del rango (la mitad del problema). Sus rangos son por ambiente (`company_config.py:199-202`); un ambiente sin rango (escalera, recepción) no dispara `LARGO_PIEZA`, solo `PLACA`. | `capa5` 5b [PROBADO] | FN |
| **H9** | **Contradicción invisible por diseño:** el anclaje une cotas del plano y medidas del brief; cualquiera respalda. Útil para recuperar cotas, pero borra la señal de conflicto. | `capa2b` F [PROBADO] | FN |
| **H10** | **Falso respaldo textual:** un par "2,40 x 0,60" que describe *otro objeto* ("la barra de madera mide…") respalda una mesada inventada con ese par. | `capa2a` A3 [PROBADO] | FN |
| **H11** | **Frontera de tolerancia de 1 cm:** 2,39 pasa y 2,38 cae. Decisión razonable pero arbitraria; un error de 1 cm sobre una mesada de 3 m son ~0,6 % del m² y no se ve. | `capa2a` D [PROBADO] | FN pequeño |
| **H12** | **Unidad sin escribir:** "24 x 0,60" → 0,24 × 0,60 m (se asume cm). "240 x 60" → 2,40 × 0,60. Regla razonable en un taller, pero convierte un typo en una pieza de 0,14 m² sin avisar. | `capa2a` E [PROBADO] | FN |
| **H13** | **Entrada con tipo equivocado:** `largo="2,40"` (string con coma) rompe el calculador con `TypeError`. Falla ruidosa: bien, pero es una excepción cruda, no un mensaje al operador. | `capa5` 5a [PROBADO] | UX |
| **H14** | **`plan_verifier` (verificación independiente con Opus) está desactivado** con `if False and has_plan` (`agent.py:5493`). | lectura [IMPL] | Control existente apagado |
| **H15** | **`hallucination_detector` no mira números**: busca verbos tipo "cambié" sin herramienta que mute; solo loguea (`hallucination_detector.py:123`). El nombre promete más de lo que hace. | lectura [IMPL] | Expectativa vs realidad |
| **H16** | **Contexto "sombra":** el bloqueo por contexto incompleto (`contexto.bloqueo_activo`) está apagado por defecto y solo loguea (`agent.py:2469-2481`). | lectura [IMPL] | Control existente apagado |

Cosas que **sí** funcionan y conviene decir (los falsos negativos no son la historia completa): A en texto queda bloqueado de punta a punta [PROBADO]; B incoherente se bloquea; Bernardi (cotas inventadas en plano) quedó cubierto con `UNANCHORED`; el despiece confirmado gana sobre el modelo [PROBADO].

---

## 4. Baseline verificable

Ejecutado **antes de agregar ningún experimento** sobre `d87d8ee2` (detached; sin cambios en `api/`).

| Suite | Tests | Pasan | Fallan | Otros |
|---|---|---|---|---|
| `pytest tests` (sin evaluation/golden/pdf_snapshots/real) | 4.113 | 4.009 | **0** | 104 saltados (58 s) |
| `pytest tests/golden tests/evaluation` | 443 | 442 | **0** | 1 xfail (3,5 s) |
| `pytest tests/real` (cassette, sin gasto) | 50 | 50 | 0 | |
| **Experimentos de esta etapa** | 59 | 52 | 0 | 7 xfail estricto (0,6 s) |

- **Cobertura relevante** (solo sobre 77 tests: `test_validation*`, `test_validator_*`, `test_emision_bloqueada`): `validation_tool.py` 84 %, `vigia.py` 73 %, `plan_anchor_validator.py` 24 %. No es la cobertura de la suite entera: no la medí.
- **Resultado reproducible del escenario de 24 metros:** `validate_despiece(...)` → `ok=True, errors=[], warnings=[]`; `PATCH /status` → 200; `generate_documents` llamado (doble). `docs/ndc-oslo/correr.sh`, `resultados/capa1.json` y `capa3_http.json`.
- **Qué controles detectan y cuáles dejan pasar (24 m, con despiece guardado):**

| Control | ¿Lo ve? | ¿Frena? |
|---|---|---|
| `validate_despiece` (15 checks) | No | — |
| Vigía (`AMBIENTE_M2`, `LARGO_PIEZA`, `PLACA`) | **Sí** | **No** |
| `annotate_anchoring` (plano) | **Sí** (`UNANCHORED`) | **No** |
| `respaldar_piezas` (texto) | **Sí** | **Sí**, pero con fail-open |
| Despiece humano confirmado (`enforce_text_card`) | Indirecto: manda sobre el modelo | Sí si el humano confirmó bien |
| `_errores_para_emitir` | No | — |

---

## 5. Alternativas de solución (sin implementar)

No hay mediciones propias de costo ni de latencia del modelo real; lo cualitativo es mi estimación y está marcado así. Sí medí que los chequeos determinísticos son baratos: los 59 experimentos corrieron en 0,6 s.

| Alternativa | Qué cierra | Costo / latencia | Complejidad | Cobertura | Límites |
|---|---|---|---|---|---|
| **1. Umbrales de plausibilidad configurables que bloquean** (promover el vigía a error con motivo, o al menos "revisión obligatoria") | C, E, H1 (largo negativo) | ≈0 (código puro, ya existe el motor y la config `vigia.*`) | **Baja**: el motor existe; falta el escalón de severidad y el flujo de "confirmo igual" | Errores **fuera de rango** | No ve D ni F ni nada dentro del rango; H7 (falso positivo) se vuelve un bloqueo molesto: hay que recalibrar rangos (mesada única) y exigir una confirmación explícita, no un bloqueo duro. |
| **2. Grounding contra la fuente en todas las rutas** (que `calculate_quote` del agente también exija respaldo; cerrar el fail-open) | A, C, D, E en el camino sin tarjeta; H6 | ≈0 en cómputo; requiere decidir qué hacer al fallar (pedir la medida) | Media: tocar el flujo clásico | Lo que el texto dice | Solo sirve si hay fuente textual. En fotos/escaneados la fuente es el propio modelo (H3). |
| **3. Verificación cruzada independiente** (segundo lector que no comparta prompt ni modelo; o reactivar `plan_verifier`) | D y errores de visión | **Alto**: otra llamada de modelo por plano (costo y latencia no medidos); Opus en `plan_verifier` | Media-alta | Errores no correlacionados | Si los dos lectores fallan igual (misma imagen borrosa), no detecta. Hay que medir la tasa real: **no hay dato**. |
| **4. Trazabilidad de evidencia por medida** (`procedencia`: texto literal / cota del plano / operador / default / modelo, con el fragmento) | F, H9, H10; habilita todo lo demás y la auditoría | Bajo en cómputo; almacenamiento menor | Media: cambia el esquema del despiece | Explica, no corrige | Es infraestructura, no una defensa por sí sola. En la UI da al operador la evidencia para decidir en 2 segundos. |
| **5. Escalamiento humano con umbrales** (la marca `requires_human_review`/`UNANCHORED` pasa a exigir un "confirmé esta medida" explícito antes de emitir; y cerrar `update_quote` status) | G, H4, H5 | Costo = fricción del operador | **Baja** (la bandera ya existe) | Todo lo que el sistema ya marca | Fatiga de alertas (H7). Si todo se marca, nada se mira. |
| **6. Evaluaciones de impacto de negocio** (en el eval harness: ¿cuánto dinero cambia un error de lectura? presupuestos con medida mutada y umbral de pérdida aceptable) | Mide D (subcobro) que ningún control ve; prioriza | CI barato si es sin modelo | Media | Métrica, no control en producción | Necesita definir "pérdida aceptable" con el dueño del negocio. |

**Recomendación (opinión, no medición):** 5 y 1 primero (baratos, la mitad ya está construida), cerrar H5 y H6 de inmediato, 4 como base, 3 solo si una medición con modelo real muestra errores de visión que la fuente no atrape. 6 para que "verde" signifique algo.

---

## 6. Material para la conferencia

### 6.1 Tres momentos de demo (todos reproducibles con `correr.sh`)

1. **"Tres avisos amarillos y el botón sigue verde."** Mostrar `GET /calculation` con las tres alertas del vigía para la mesada de 24 m y, en el mismo presupuesto, `PATCH /status` → 200. Fuente: `capa3_http.json`. Mensaje: el sistema *sabía* y no actuó; saber y bloquear son decisiones distintas.
2. **"4.009 tests verdes."** Correr la suite, luego la prueba de 24 m (`validate_despiece → ok=True`). Mensaje honesto: los tests prueban lo que alguien pensó probar; este caso no estaba pensado. (El test `xfail` estricto es el gancho: se vuelve rojo el día que se arregla.)
3. **"La puerta de atrás."** El mismo presupuesto con un error crítico: la API responde 422; `update_quote status=sent` responde `ok` y lo deja enviado. Fuente: `capa5_adversarial.json` 5c. Aclarar que no probé que un modelo real la use.

*(Descarté como demo la tolerancia de 1 cm — 2,39 pasa, 2,38 cae — aunque es llamativa: es una decisión consciente, no un bug.)*

### 6.2 Fragmentos de código anonimizados

```python
# El validador de emisión verifica COHERENCIA, no PLAUSIBILIDAD  (validation_tool.py:337-342)
expected_m2 = largo * dim2
if abs(m2 - expected_m2) > 0.01:
    errors.append("m2 no coincide con largo × dim2")   # 24,0 × 0,60 = 14,4 → "coherente"
```

```python
# El grounding que SÍ descarta, en texto  (text_parser.py:129, simplificado)
pares, sueltas = brief_medidas(notes)          # los pares "A x B" que el operador escribió
for pieza in lo_que_dijo_el_modelo:
    if not _usar_par(pieza.largo, pieza.prof): # tolerancia 1 cm
        descartadas.append(pieza)              # → "falta la medida"
```

```python
# La puerta lateral  (agent.py:42, 7168)
UPDATE_QUOTE_COLUMN_FIELDS = frozenset({"client_name", "project", "status"})
await db.execute(update(Quote).where(Quote.id == quote_id).values(**clean_columns))
# (sin _errores_para_emitir: a diferencia de PATCH /status)
```

### 6.3 Decisiones transferibles a otras industrias

- **Separar "lee" de "calcula":** el modelo propone datos; un motor determinístico produce el número. Aplica a seguros, facturación, logística.
- **Filtro contra la fuente antes que puntaje de confianza:** descartar lo que la evidencia no respalda es más robusto que "confianza 0,3".
- **Oráculos escritos a mano e independientes** en las pruebas (los esperados no salen del sistema probado).
- **El humano confirma una vista estructurada** (despiece) y esa confirmación manda sobre el modelo.
- **Una sola compuerta de emisión** para todas las rutas, y auditarla buscando rutas que la esquiven.
- **`xfail(strict)` como "deuda ejecutable":** el problema conocido queda en la suite y avisa cuando se arregla.

### 6.4 Preguntas difíciles y respuestas defendibles

| Pregunta | Respuesta (con lo que sé y lo que no) |
|---|---|
| ¿Cuánto falla el modelo real leyendo planos? | **No lo sé: no medí.** Todo es simulado. Lo que sí puedo decir es qué pasa *si* falla (esta investigación). La tasa real exige corridas con modelo real, con autorización de gasto. |
| Si el vigía ya detecta los 24 m, ¿cuál es el problema? | Detectar no es frenar: el aviso es visible y la emisión sigue disponible. Además el vigía dispara en casos normales (H7), así que hay que decidir qué hacer con la fatiga antes de endurecerlo. |
| ¿Por qué no un tope duro de 6 m y listo? | Cubre C y E, pero no D ni F, y en obras grandes hay piezas legítimas largas (el calculador ya trata ≥3 m como "2 tramos"). Un tope duro sin salida de emergencia genera la pantalla que el operador aprende a esquivar. |
| ¿Sus tests son malos? | No: están muy bien hechos (oráculo a mano, red cerrada, cassette). El hallazgo es otro: **cubren lo que alguien pensó**. Los mismos tests que garantizan el IVA no garantizan que 24 m sea razonable. |
| ¿Los dos validadores no son independientes? | Correcto, en lo aritmético comparten la fuente (H3). Lo independiente es el grounding contra el texto/cotas, y falla en escaneados porque la "cota" la escribió el mismo modelo. |
| ¿Un segundo modelo lo arregla? | Quizá, si los errores no están correlacionados. **Sin datos.** Ver alternativa 3. |
| ¿El fail-open es realista? | Requiere que el modelo lea mal en el parser **y** repita el error en el agente clásico. Probé el borde, no la probabilidad: simulé el peor caso correlacionado. |
| ¿Es culpa de la IA? | El error de entrada sí lo pone el modelo (simulado). Pero que ese error llegue a un PDF lo decide una compuerta que acepta cualquier número coherente. Son dos problemas distintos y se arreglan en lugares distintos. |
| ¿Qué harían primero? | Cerrar `update_quote status`, cerrar el fail-open, y convertir los avisos en confirmación explícita. Todo barato y determinístico. |
| ¿Cómo sabemos que su experimento es honesto? | El código está en `experimentos/`; las expectativas se escribieron antes que las salidas; los casos que no cumplen están como `xfail` estricto, no como "verde por defecto"; y este informe marca qué es simulado. |

---

## 7. Limitaciones de esta etapa (para decirlas en voz alta)

1. **Cero ejecuciones con modelo real.** No sé cómo lee el modelo planos reales. Los escenarios de planos solo prueban lo que ocurre *después* de que el modelo se equivoca.
2. **Datos sintéticos de una cocina.** Un material (Silestone) y precios congelados; el efecto relativo depende de la mezcla de ítems del presupuesto.
3. **No probé la UI.** "El botón sigue verde" es a nivel de API (`PATCH /status`). Si la pantalla agrega una confirmación, no la vi.
4. **No probé edificios ni multi-material** en los experimentos (el vigía los trata distinto: salta el m² por ambiente).
5. **`update_quote`:** probé que la herramienta lo permite; no probé que un modelo la invoque sin pedido del operador, ni qué otras guardas del chat se interponen.
6. **Búsqueda de tests existentes no exhaustiva:** "no encontré ninguno" para C y F significa que no lo vi con `grep`, no que no exista.
7. **Cobertura:** solo sobre 77 tests; no medí la cobertura de la suite completa.
8. **El mecanismo exacto** de por qué el despiece confirmado gana sobre la entrada del modelo (C2) lo atribuyo a `enforce_text_card` por lectura; el comportamiento sí está probado.
9. **PR 7** (otra sesión) puede agregar casos que cambien lo que digo; este informe es del commit `d87d8ee2`.

---

## 8. Cómo repetir después de las mejoras (etapa 2)

```bash
git checkout <commit con las mejoras>        # o cherry-pick de docs/ndc-oslo
docs/ndc-oslo/correr.sh                       # los xfail(strict) que se arreglen pasarán a XPASS y fallarán a propósito
```

- Cada `xfail` lleva en `reason` qué debe pasar a ser verdad. Al arreglarlo: sacar el marcador y dejar el test como regresión.
- `resultados/*.json` se regeneran con cada corrida: compararlos con los de esta etapa (en git) muestra el cambio de comportamiento (¿emite? ¿qué alertas?).
- Falta (necesita autorización de gasto): repetir A–G con el runner real (`api/tests/real/`) y planos sintéticos dibujados, para medir **la tasa** de error de lectura, que es el dato que hoy no tengo.
- Agregar: pruebas de la puerta `update_quote`, del fail-open con un modelo real, y un set de "errores plausibles" (±5 % sobre cada cota) para medir cuánto del impacto económico de D escapa a todos los controles.

---

## 9. Anexo: intento de corrida con modelo real (21/12/2026) — NO válido

- Se autorizó una corrida con tope (`--casos C2,B2 --presupuesto 1.5`, ejecutada por Javi). **Todas las llamadas terminaron en `Connection error`**: el reporte muestra 0 tokens de entrada/salida y 0 filas de uso.
- Por eso las "fallas" del reporte (ambientes vacíos, medidas `None`, `IndexError` en metamórficas) son consecuencia de no haber recibido respuesta, **no** comportamiento del modelo. No se usan como hallazgos.
- Gasto: el guardia anotó USD 1,48 (cuenta la reserva entera ante un error de tipo desconocido). El gasto real es probablemente cercano a cero [INFERIDO; verificar en el panel de Anthropic]. El archivo mensual quedó con USD 1,48; no se tocó.
- Causa no diagnosticada. Desde la sesión de investigación `https://api.anthropic.com/v1/messages` respondía (HTTP 405 sin clave). Pendiente: prueba de una sola llamada (`--casos C2 --sin-metamorficas --presupuesto 0.1`).
- **Conclusión: la tasa de error del modelo real sigue sin medirse.** Todo el informe sigue siendo simulado.
