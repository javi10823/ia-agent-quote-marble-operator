# Arquitectura de Valentina (agente de presupuestos de D'Angelo Marmolería)

Estado: `main` al 21/12/2026, después de los 4 grupos del eval harness (#829 a #832) y del PR #833 (vigía con confirmación).
Cada número lleva una etiqueta: **[medido]** (se midió en este repo, con fecha), **[config]** (sale de `api/catalog/config.json`, editable) o **[código]** (leído del código, sin ejecutar). Si no tiene etiqueta es una descripción.

Documentos que complementan este: `CLAUDE.md` (guía rápida), `api/CONTEXT.md` (system prompt del agente), `docs/eval/README.md` (las 5 capas de evaluación), `api/tests/real/README.md` (modelo real con tope de gasto), `bench-planos/README.md` (banco de lectura de planos), `docs/ndc-oslo/INFORME.md` (auditoría adversarial).

---

## 1. Qué es y qué NO hace el modelo

Herramienta interna: el operador escribe un brief o sube un plano, y Valentina arma presupuestos (PDF + Excel) para mesadas de mármol, granito y sintéticos.

**Regla de oro de la arquitectura: el modelo no calcula plata.** Lee, clasifica y propone (qué piezas hay, qué material, qué servicios). El importe lo calcula código determinístico (`calculator.calculate_quote`) con `Decimal`, precios de catálogos JSON y reglas editables. El modelo puede equivocarse en lo que *entra* al cálculo; no en el IVA ni en la suma.

| Capa | Tecnología |
|---|---|
| Backend | FastAPI, Python, SQLAlchemy 2 async, PostgreSQL (Railway) |
| Frontend | Next.js 14 + TypeScript + Tailwind (Vercel) |
| IA | API de Anthropic. Modelo del agente por defecto `claude-sonnet-4-6` y de planos `claude-sonnet-5-5` (`api/app/core/config.py`, se pisan por variable de entorno); se puede usar Opus para planos y para después del despiece [config `ai_engine`] |
| Documentos | PDF con fpdf2, Excel con openpyxl, subida a Google Drive (Service Account) |
| Streaming | SSE (`StreamingResponse`), sin WebSockets |
| Datos de negocio | `api/catalog/*.json` (precios sin IVA, fuente de verdad) + `config.json` editable desde la pantalla Configuración |

---

## 2. Mapa del sistema

```mermaid
flowchart TD
    OP[Operador] --> WEB[Web Next.js: lista, chat, Paso 1 / Paso 2 / Despiece / Cálculo, Configuración]
    WEB -->|REST + SSE| API[FastAPI]
    API --> AG[AgentService: loop agéntico con herramientas]
    API --> QE[quote_engine: lectura, contexto, cálculo, vigía]
    AG --> LLM[(Anthropic API)]
    QE --> LLM
    QE --> CALC[calculator: determinístico]
    CALC --> CAT[(catálogos JSON + config editable en la base)]
    API --> DB[(PostgreSQL: quotes, pedido, auditoría, tokens)]
    API --> DOC[PDF + Excel] --> DRV[Google Drive]
```

Módulos del backend (`api/app/modules/`):

| Módulo | Para qué |
|---|---|
| `agent` | `agent.py` (loop agéntico, ~herramientas del modelo), `router.py` (REST: quotes, pedido, emisión), `tools/` (catálogo, planos, documentos, Drive, validación) |
| `quote_engine` | Todo lo determinístico y la lectura: `calculator.py`, `text_parser.py`, `brief_splitter.py`, `cotas_extractor.py`, `multi_crop_reader.py`, `dual_reader.py`, `plan_anchor_validator.py`, `context_requirements.py`, `pedido.py`, `vigia.py`, `despiece_accuracy.py`, `ia_metricas.py` |
| `config_ui` | Pantalla Configuración: cada regla editable es un `Campo` con tipo, límites y valor por defecto (`campos.py`) |
| `catalog`, `business_rules`, `analytics`, `observability`, `usage`, `auth`, `gmail` | Catálogos, vista de reglas, métricas, auditoría y costo de tokens, login, correo |

Herramientas que ve el modelo (`TOOLS` en `agent.py`): `list_pieces`, `catalog_lookup`, `catalog_batch_lookup`, `check_stock`, `check_architect`, `read_plan`, `calculate_quote`, `patch_quote_mo`, `update_quote`, `generate_documents`.

---

## 3. El flujo de un presupuesto

### 3.1 Un pedido son varios presupuestos

Un **pedido** es una raíz con N presupuestos hijos: **uno por ambiente × material** (`bd["ambiente"]`). Dos opciones de material = dos presupuestos, cada uno con su flete y sus servicios (decisión del dueño). Rutas: `GET/PATCH /pedido`, `POST /pedido/confirmar`, `/pedido/ambientes/{clave}/medidas`. La pantalla «nueva» (lista de ambientes a la izquierda) es la de siempre; se controla con `contexto_por_ambiente.vista_por_ambientes` [config]; un pedido con plano también va a ella.

### 3.2 Pasos

```mermaid
flowchart TD
    A[Brief de texto y/o plano] --> B{¿Hay plano?}
    B -- texto --> S[brief_splitter: reparte por material y ambiente. El LLM solo devuelve índices de línea]
    S --> T[text_parser: el LLM lee piezas]
    T --> R[respaldar_piezas: descarta lo que el texto NO respalda, tolerancia 1 cm]
    B -- plano --> P[Lectura de plano, ver 4]
    R --> C[Tarjeta de despiece]
    P --> C
    C --> H[Operador confirma: Paso 1 datos, Paso 2 contexto por ambiente, Despiece]
    H --> E[enforce_text_card: el cálculo usa el despiece CONFIRMADO, no lo que escriba el modelo]
    E --> K[calculate_quote: determinístico]
    K --> V[validate_despiece: 15 chequeos + vigía]
    V --> G{Compuerta de emisión}
    G -- errores graves o medidas raras sin confirmar --> X[422: no se emite, el borrador queda guardado]
    G -- ok --> D[PDF + Excel + Drive]
```

1. **Paso 1:** datos del cliente y de la obra, y lectura (texto o plano).
2. **Paso 2 (contexto):** preguntas por ambiente (pileta, zócalo, anafe, borde). Lo pregunta el sistema, no el modelo. Con `contexto.por_ambiente_desde` ambientes o más se pregunta ambiente por ambiente [config].
3. **Despiece:** el operador revisa y confirma las piezas con medida. Una pieza sin medida bloquea.
4. **Cálculo:** `calculate_quote` con el despiece confirmado. Si cambia algo que cobra, el cálculo queda marcado `calculo_desactualizado` y no se emite hasta recalcular.
5. **Emisión:** compuerta única (sección 6), después PDF + Excel + Drive.

---

## 4. Cómo se leen los planos

```mermaid
flowchart TD
    PL[Plano PDF o imagen] --> X{¿Tiene capa de texto?}
    X -- sí --> CE[cotas_extractor: cotas por código]
    X -- no: foto o escaneado --> VC[vision_cotas / scanned_plan_pieces: LLM transcribe cotas]
    CE --> MC[multi_crop_reader: topología por LLM, medidas por región, ranking de cotas y guardrails en código]
    MC -. si falla .-> DR[dual_reader: dos modelos + reconciliación]
    VC --> AN
    MC --> AN[plan_anchor_validator: marca UNANCHORED cualquier valor que no esté en las cotas del plano]
    DR --> AN
    AN --> TJ[Tarjeta de despiece con estado por medida]
```

- **Normalización en código:** coma decimal, unidades; si ≥80 % de las cotas son >100 se asume milímetros y se divide por 1000.
- **Anclaje:** `plan_anchor_validator` no borra, **baja el estado a `UNANCHORED` y pide revisión humana**. Es lo que evita que el modelo invente una medida plausible que no está en el plano.
- **Confianza:** topes por región (0,65 / 0,5 / 0,35) y 0,3 si el valor está fuera de ranking y de rango típico. Una confianza baja fuerza «DUDOSO» en la UI; no calcula ni bloquea sola.
- **Manuscritos:** decisión del dueño (04/12): un croquis a mano no es entrada confiable; queda en el banco como caso conocido, fuera del número oficial.
- **Grounding en texto vs plano:** en texto el filtro es duro (`respaldar_piezas` descarta); en plano es blando (marca y conserva). Son dos filosofías en el mismo sistema.

---

## 5. El motor de cálculo y las reglas de negocio

- `calculate_quote` es determinístico: m² con `Decimal` (se suma exacto y se redondea **solo el total**, 2 decimales, mitad hacia arriba), precios de catálogo ×1,21 de IVA (USD `floor`, ARS `round`), mano de obra, flete, merma, descuentos.
- **Reglas en código (cumplimiento duro):** merma solo en sintéticos y por familia del catálogo; Negro Brasil nunca merma; flete por zona; pegado de pileta una vez por pileta; edificio sin colocación, precio unitario = lista ÷ 1,18 sobre el umbral de m², flete de edificio de 4 viajes por defecto (`building.fletes_por_defecto`) [config].
- **Reglas en prompt (guía, no se ejecutan):** `api/rules/*.md` y `api/CONTEXT.md` van al system prompt del agente.
- **Nada de negocio hardcodeado:** todo número de negocio vive en `config.json` y se edita desde Configuración (`config_ui/campos.py`). Al arrancar, `catalog_dir._sync_config_keys` agrega a la base las claves nuevas del archivo sin pisar lo que el taller ya editó; las listas no se mezclan, salvo `claves_que_sobreviven_al_calculo`, que se completa (`config_merge.LISTAS_QUE_SE_COMPLETAN`).
- **Catálogos:** 15 JSON sin IVA; algunos con precios viejos (ver `CLAUDE.md`).

---

## 6. Controles antes de emitir

Tres mecanismos, de más duro a más blando:

| Mecanismo | Qué hace | Efecto |
|---|---|---|
| **`validate_despiece`** (`validation_tool.py`) | 15 chequeos de coherencia: IVA, total de material, merma, pegado de pileta, m² vs piezas, MO, colocación, regrueso, total general, regrueso con 1 ml por defecto, pieza sin medida, servicio confirmado que no se cobra, cálculo desactualizado, dato inválido (NaN, texto, negativo, fila que no es fila) | **Bloquea** la emisión (422 con la lista de motivos; la web los muestra como texto) |
| **Vigía** (`vigia.py`) | Avisos de medidas raras: `AMBIENTE_M2`, `LARGO_PIEZA`, `PROFUNDIDAD`, `PLACA`, `PRECIO_CATALOGO`. Rangos y severidad en `vigia.*` [config] | Severidad `info` solo muestra; `confirmar` pide la confirmación del operador antes de emitir (#833) |
| **Intervención humana** | Contexto incompleto, pedido incompleto, pieza sin medida | Bloquea hasta que el operador completa |

**Compuerta única:** `errores_que_bloquean_emision()` (`validation_tool.py`) la usan validar, generar, regenerar, el cambio de estado, la herramienta del chat y, desde #833, `update_quote`. Interruptor: `emision.bloqueo_por_errores_activo` (encendido por defecto, editable en Configuración > Paso 2). Apagado, no frena y registra `[emision-sombra]` en el log. Si falta la clave, bloquea.

**Brecha conocida (H6, documentada, 7 `xfail` abiertos):** si el filtro de texto descarta todas las piezas, no hay tarjeta de despiece y el flujo cae al agente clásico, cuyo `calculate_quote` no se ancla a nada. Detalle y remediación en `docs/ndc-oslo/REMEDIACION.md`.

**Lo que ningún control ve:** una medida equivocada pero coherente (p. ej. 2,20 en vez de 2,40) y la contradicción entre plano y texto. El único control posible es contra la fuente.

---

## 7. Evaluación del sistema (las cinco capas)

Detalle, comandos y mediciones en `docs/eval/README.md`.

| Capa | Qué es | Dónde corre | Costo |
|---|---|---|---|
| **A. Golden** | Recorrido completo del operador contra la API real; lo único falso es el modelo (cassette escrito a mano), esperados derivados a mano, red bloqueada. `api/tests/golden/` (`cassette.py`, `entorno.py`, `flujo.py`, `servidor_e2e.py`) | pytest y CI | USD 0 |
| **B. Invariantes y fuzzing** | Propiedades del cálculo y entradas al azar con semilla fija (`random.Random(20261221)`), sin hypothesis | pytest y CI | USD 0 |
| **C. Modelo real** | `api/tests/real/`: los mismos casos contra Claude de verdad, con guardia de gasto (tope por corrida USD 3, por caso 12 llamadas / USD 0,60, mensual USD 15 en `~/.marble-real/gasto.json`, una corrida a la vez, solo `api.anthropic.com`) | a mano, `--seco` / `--gastar` | ~USD 1,27 por corrida [estimado]. **Cada corrida paga la autoriza el dueño por escrito. Todavía no se ejecutó ninguna** |
| **D. Smoke de producción** | `api/scripts/smoke_produccion.py`: solo GET, un host permitido, tope 25 pedidos, token solo por `MARBLE_SMOKE_TOKEN` | a mano, nunca en CI | USD 0. **Nunca se corrió contra producción** (solo `--seco`) |
| **E. Gate del PR** | `ci.yml` (Backend, `e2e-backend-real`) y `web-ci.yml` (lint, typecheck, unit, build, `e2e-tests (1/2)` y `(2/2)`) | GitHub Actions | USD 0 |

Además:
- **Playwright contra el backend real** (`web/tests/e2e-real/`): flujo A, flujo B y «hermano intacto» (reconfirmar el Paso 2 no reescribe un presupuesto ya calculado).
- **Importes aprobados** (`api/tests/evaluation/`): 34 ejemplos validados y 9 presupuestos históricos emitidos recalculados contra el sistema. Hoy 4 coinciden, 5 coinciden con una excepción explicada (inglete 45 no expresable) y 0 difieren [medido].
- **Tamaño de la suite** [medido 21/12/2026, `main`]: API 4147 pasan, 104 omitidos, 0 fallan; golden + evaluación 456 pasan y 1 `xfail`; Playwright real 3 de 3; vitest 289.
- **Regla para sumar casos:** solo ante un bug real o un riesgo nuevo, con referencia aprobada por el dueño, y el caso entra **en rojo antes del arreglo**. Cada test nuevo lleva su mutante (romper el código, ver que falla, restaurar).
- **Auditoría adversarial** (`docs/ndc-oslo/`): 59 experimentos con salidas del modelo simuladas a mano para ver qué errores plausibles llegan a emitirse. Reproducible con `docs/ndc-oslo/correr.sh`.

Lo que **no** cubre el harness: el comportamiento del modelo real con planos reales (capa C sin ejecutar), producción real (capa D sin ejecutar) y calidad de la lectura visual fuera del banco.

---

## 8. Precisión del modelo: qué medimos y con qué

Hay cuatro instrumentos distintos. Miden cosas diferentes y no se mezclan.

### 8.1 Banco de lectura de planos (`bench-planos/`, `api/scripts/bench_planos.py`)
- 13 planos reales anonimizados con el resultado que cobró el taller (`esperado.json`). Se corre a mano con modelos de producción, **no hay CI** (decisión del dueño, 05/12).
- Puntaje 0 a 100 % por caso: m² 30, piezas 25, zócalo 15, faldón 15, tramos en blanco 15. Inventar una medida donde el taller dejó en blanco vale 0. Una dimensión sin vara se saca y se reponderan las demás (columna «cobertura»). Nunca puntúa precios.
- Comando: `python scripts/bench_planos.py --n 5 --puntuar`; con `--base bench-planos/lineas-base/casos.json` sale con código 1 si algún caso regresa.
- **Línea base [medido, 11/12/2026, N=5, modelos de producción]: 94,2 % global.** 12 de 13 casos entre 99 y 100 %; **c03 (vivienda de cuatro sectores) es inestable, 10 a 36 %** y es el que arrastra el global. c04 (a mano) queda fuera del número oficial.
- Antes de medir, el script verifica que `PLANOS_MODEL` y `ANTHROPIC_MODEL` existan (un modelo caído parecería un fallo de lectura). Las fallas de la API se reintentan hasta 2 veces y se cuentan aparte (`infra`), no como error de lectura. Reporta tokens y latencia por corrida.
- Servicios: `scripts/comparar_servicios.py` compara **qué servicios** cobra el sistema contra los del taller (tipo y cantidad, no monto).

### 8.2 Banco del agente con despiece confirmado (`api/scripts/bench_agente.py`)
Mide el turno que viene después de la lectura: con el despiece ya confirmado, qué inputs arma el agente para `calculate_quote`. Base SQLite en memoria, nunca la de producción; sirve para comparar variantes del loop sin tocar producción. Los briefs de `api/scripts/bench_briefs/` corren por el endpoint real de chat. Este script y `bench_briefs/run.py` **gastan con la clave que encuentren**: leer sus advertencias antes de correrlos.

### 8.3 Pruebas metamórficas de cotas (`api/scripts/cotas_metamorficas.py`)
Transforma los planos con texto del banco (posición, tamaño de hoja, escala, rotación) y verifica que las cotas leídas no cambien. Así se encontraron la carátula del 10 % y el texto girado 180°.

### 8.4 Precisión medida en producción con datos reales
- `despiece_accuracy.py`: por cada presupuesto con plano compara la lectura original de la IA (`dual_read_ai_original`) con el despiece que el operador confirmó, tramo por tramo: **acertada**, **corregida**, **inventada** (la IA la puso y el operador la sacó) y **faltante** (el operador agregó una que la IA no leyó).
- `ia_metricas.py` y la pestaña «Datos de la IA»: % de piezas corregidas = (corregidas + inventadas + faltantes) / tramos que leyó la IA, por mes; solo cuentan los meses con `casos_min_por_mes` casos o más [config]. El costo de IA sale de `token_usage`.
- `caso_ia.py` / `casos_ia.py` / `casos_export.py`: cada presupuesto verificado guarda un caso (brief, lectura de la IA, despiece confirmado, correcciones, precisión, tokens) y se puede exportar anonimizado (`anonimizar.py`). Es la materia prima para un banco con casos reales y para decidir si conviene un modelo propio (`modelo_propio.*` [config]: casos acumulados mínimos, costo de hosting, factor de costo).
- **Vigía calibrado:** `scripts/calibrar_vigia.py` sugiere rangos de m² a partir del banco y, opcional, de producción (solo imprime, no cambia la config).

### 8.5 Cómo leer los números
- 94,2 % es **lectura de planos del banco**, no «el sistema acierta el 94 % de los presupuestos». El importe final depende además de lo que el operador confirma y de las reglas de cálculo, que se prueban aparte (capas A/B y evaluación).
- Hay ruido del modelo: para decidir un cambio, comparar contra la línea base con N=5 y mirar el mínimo y la media, no una sola corrida.
- La precisión **en producción** (8.4) todavía no está resumida en este documento: sale de la pestaña «Datos de la IA» con datos vivos.

---

## 9. Observabilidad y trazabilidad

- `audit_events` y `log_bd_mutation` (con hashes) registran cambios del desglose; `log_m2_audit` compara m² del calculador contra las piezas.
- `token_usage` guarda el costo por origen.
- Cada caso verificado deja un snapshot (`caso_ia`).
- **Límite conocido:** no hay procedencia por medida en producción (`source="TEXT"` está a nivel de tarjeta; hay marcas como `_from_text`, `prof_por_defecto`, `status`). La procedencia por medida solo existe en el oráculo de los tests golden.

---

## 10. Cómo correr todo

Variables mínimas para pytest sin tocar nada real (desde `api/`):

```bash
export DATABASE_URL="sqlite+aiosqlite://" SECRET_KEY=x GOOGLE_DRIVE_FOLDER_ID=x APP_ENV=test ANTHROPIC_API_KEY=x
python -m pytest tests -p no:cacheprovider --ignore=tests/test_pdf_snapshots.py -q   # API completa (golden y evaluación incluidos)
python -m tests.real.correr --seco                                                    # modelo real: solo plan y costo, sin gastar
python scripts/smoke_produccion.py --seco                                             # smoke: solo plan
python scripts/bench_planos.py --n 5 --puntuar                                        # banco de planos (gasta con modelo real)
```

Web (desde `web/`): `npx tsc --noEmit`, `npx eslint src`, `npx vitest run`, `npm run test:e2e:real` (Playwright contra el backend real con cassettes).

Cuidado: `api/tests/conftest.py` usa `os.environ.setdefault`, así que hereda `ANTHROPIC_API_KEY` y `DATABASE_URL` reales si están exportadas en el shell. Usar siempre las variables de arriba.

---

## 11. Deuda y decisiones abiertas

- **H6** (camino sin tarjeta de despiece, 7 `xfail`): sin cierre.
- **Largo 24 m en vez de 2,40 m:** el vigía avisa y pide confirmación desde #833, pero no hay un tope duro de plausibilidad.
- Medidas coherentes pero equivocadas y contradicción plano vs. texto: sin control posible salvo contra la fuente.
- Dos GET que escriben: `GET /api/quotes/{id}` (completa cliente de forma diferida) y `GET /api/quotes/{id}/calculation` (`refrescar_marca` del vigía). Decisión pendiente del dueño.
- Reglas de negocio abiertas: flete de Funes/Ibarlucea en el catálogo, inglete 45, método de descuento de arquitecta, ejemplos inconsistentes, stock.
- Primera corrida paga del modelo real y smoke contra producción: pendientes de autorización del dueño.
- Corrida semanal del modelo real y skill `marble-real`: documentadas, no creadas.
- `syrupy` falta en el venv local (el CI sí lo tiene): `test_pdf_snapshots.py` se ignora localmente.
- Catálogos con precios desactualizados (ver `CLAUDE.md`).
