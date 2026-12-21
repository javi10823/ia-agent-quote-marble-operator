# Hallazgos adicionales — remediación defensiva (fuera de la rama `feat/emision-anomalias-confirmar`)

Cada uno es independiente y se arregla en su propio PR. IDs = los de `INFORME.md` §3. Estado a `d87d8ee2` + la rama.

| ID | Qué pasa | Evidencia | Arreglo defensivo propuesto | Riesgo / costo |
|---|---|---|---|---|
| **H6 — CERRADO** (rama `fix/h6-sin-tarjeta`; quedan abiertos los 4 xfail de capa 1, que prueban el validador sin tarjeta) | **Salida abierta del respaldo de texto.** Si `respaldar_piezas` descarta todo, no hay tarjeta y el flujo cae al agente clásico, que calcula sin respaldo (y sin despiece, así que el vigía y la nueva confirmación no ven nada). | `capa4_texto_e2e.json`, xfail estrictos `test_capa4_*` | Si el texto trae medidas pero ninguna se respalda, **no** seguir con el cálculo del modelo: dejar «falta la medida» y pedirla. Alternativa: que `calculate_quote` sin tarjeta exija respaldo contra el texto del operador | Medio: toca el flujo del agente clásico |
| **H1** | Largo ≤ 0 o cantidad enorme: el calculador acepta (m² −1,44; total USD −373; ×100 → USD 70.999) y el validador lo da por coherente. | `capa5_adversarial.json` 5a | Error duro en `calculate_quote`/validador: largo, prof y cantidad > 0 y cantidad ≤ tope configurable | Bajo |
| **H13** | `largo` como texto con coma («2,40») rompe el calculador con `TypeError` crudo. | `capa5` | Convertir/validar tipos con mensaje al operador | Bajo |
| **H9** | El anclaje une cotas del plano y medidas del brief: una contradicción plano-vs-texto queda invisible. | `capa2b` F | Anclar contra cada fuente por separado y avisar si difieren | Bajo-medio |
| **H10** | Un par «A x B» del brief que describe otro objeto respalda una mesada inventada. | `capa2a` A3 | Respaldar solo pares cerca de una palabra de pieza/ambiente | Medio (falsos positivos) |
| **H3** | En planos escaneados la referencia de anclaje son cotas que transcribió el mismo modelo. | `capa2b` G circular | Sin fuente independiente no hay anclaje real: marcar «sin fuente» y exigir confirmación | Medio |
| **H8** | El vigía no tiene rango para ambientes fuera de la config (escalera, recepción): no avisa `LARGO_PIEZA`. | `capa5` 5b | Rango genérico de respaldo por ambiente desconocido | Bajo |
| **H7** | `AMBIENTE_M2` dispara con una mesada única normal de 1,44 m² (mínimo cocina 1,5). | `capa3_http` | Recalibrar mínimo o aplicar solo con ≥2 piezas. Hoy es `info`, no molesta al emitir | Bajo |
| **H14** | `plan_verifier` (segunda lectura con Opus) apagado con `if False`. | `agent.py:5493` | Decidir con datos si se reactiva; implica costo por plano | Alto (costo) |
| **H16** | El bloqueo por contexto incompleto (`contexto.bloqueo_activo`) está apagado, solo loguea. | `agent.py:2469-2481` | Evaluar con el log «contexto-sombra» si hay falsos positivos y prenderlo | Medio |
| **H15** | `hallucination_detector` no compara números con la fuente (el nombre promete más). | `hallucination_detector.py` | Renombrar o documentar; el control real es `respaldar_piezas` | Bajo |
| **H11/H12** | Tolerancia de 1 cm y «sin unidad = cm» son decisiones razonables pero silenciosas. | `capa2a` | Anotar en el despiece cuando se asumió una unidad | Bajo |
| **D, F** | Errores dentro del rango y contradicciones: ningún control de plausibilidad los ve. | `capa1`, `capa2b` | Solo con evidencia por medida (procedencia) y verificación independiente: ver INFORME §5 alt. 3 y 4 | Alto |

Cerrado en la rama: **H4** (aviso que no frena, para `LARGO_PIEZA`/`PLACA`) y **H5** (`update_quote` salta la compuerta).


## H6 — cómo se cerró
`parse_brief_to_card` (`text_parser.py`): si el texto trae una medida de pieza (par «A x B» o largo suelto ≥ `contexto.parser_largo_min_pieza_m`, 0,5 m) y el respaldo descarta TODAS las piezas del modelo, devuelve una tarjeta sin tramos con esas piezas en «falta la medida» (antes `None` y el flujo seguía sin tarjeta). Textos con solo un zócalo de 10 cm o un recorte de bacha siguen como antes. Sin llamadas al modelo. Cambio de comportamiento: donde antes el agente clásico calculaba con la lectura del modelo, ahora el operador carga la medida en el Paso 2. Límite: si el modelo no devuelve nada (`parse_measurements` → None) el camino sigue sin tarjeta; y las lecturas D/F con la medida correcta presente en el texto sí se descartan, pero un 2,20 que el texto respalda de casualidad no.
