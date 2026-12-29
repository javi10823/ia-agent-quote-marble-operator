# Known Issues · Sprint 2-5

Este archivo lista bugs conocidos, deuda técnica y gaps detectados en audit que NO bloquean merge pero deben revisitarse en Sprint 5 (QA + perf).

Reglas:
- Cada item documenta: PR de origen, severidad, descripción, plan
- Severidades: BLOCKER (bloquea producción), MAJOR (visible al usuario), MINOR (cosmético/test)
- Cuando un item se resuelve, mover a sección "Resueltos" con commit hash

## Issues abiertos

### banco-agente-07-12-2026 · MAJOR · Pulido y turno automático "Paso 2" (c13, c05)

Medido con `bench_agente.py` (c13 y c05, 5 corridas): ya no hay corridas sin calcular, pero quedan dos hallazgos de producto que **decide Javi con el taller**:
- **Pulido:** `api/rules/plan-reading.md:96` y `:399` dicen que "borde/frente pulido" del plano se cobra como PUL. En c13 y c05 el taller no lo cobró (2 de 2). El agente pregunta los metros todos los turnos y, a veces, los inventa. Propuesta: si el plano dice pulido es terminación incluida; PUL solo si el operador lo pide, con metros. Falta confirmar con el taller cuándo cobran PUL.
- **Turno automático "Paso 2"** (`DespieceView.tsx:189-201`): se manda sin que el operador vea las preguntas del turno 1. En 2 de 5 corridas de c13 el agente calculó ahí y cobró anafe (el taller no): puntaje 90-92,5 en vez de 100.
- **c05** cobra siempre "Agujero y pegado pileta" (`defaults.sin_pileta_cobra_agujero`): es la pregunta abierta del caso Marina, más arriba.

### banco-05-12-2026 · MAJOR · c03 y c11: reglas del taller sin confirmar (esperan respuesta del taller)

**Origen:** presupuesto del taller de c03 (ECIC Palos Verdes, 27/11) y notas de c11. Estado del banco el 05/12: c03 38,7 %, c11 91,4 % (global 94,3 %). Lo que sigue **no se implementa hasta que el taller responda**; las preguntas ya se las pasó Javi. Cuando respondan, Javi pasa las respuestas y se fijan reglas + varas con el skill `efectividad-lectura-planos`.

**c03 (vivienda: cocina, 2 baños, lavadero, quincho):** la vara se corrigió a 10,46 m² (2 baños + cocina completa). El sistema deja en blanco la pata superior de la cocina por regla («no adivinar», se ve en 8 de 10 corridas) y el taller la cobró como 2,46 × 0,60 (= 1,16 + 1,30, sumando cotas). Preguntas al taller:
1. ¿De dónde sale el 2,46 (suma de cotas del plano, medida en obra, otra regla)? Recomendada: «la sumamos de las cotas y la confirmamos en la toma de medidas».
2. ¿Donde hay alzada no va zócalo del mismo lado? (alzadas 0,60×0,65 y 1,16×0,65 aparte; zócalos 1,30 y 2,70). Recomendada: sí.
3. ¿El faldón (1,60×0,04 por baño) va siempre al frente de toda mesada de baño? Recomendada: sí, siempre.
4. ¿Qué lados llevan zócalo en el lavadero (5,63 ml = 4,43 + 0,60 + 0,60)? Recomendada: los que dan contra pared.
**Si el taller confirma el punto 1:** proponer la pata completa marcada VERIFICAR en vez de dejarla en blanco (medir con c03 N=10 y vigilar c01/c12/c13). **Si no responde:** c03 queda como decisión de producto abierta.

**c11 (cocina, 3 baños y toilette):** falta el zócalo derecho de la cocina (0,60 ml) y lo que el taller agregó en el toilette (pieza 0,40×0,30, 1,40 ml de laterales, faldón 1,30×0,50; material «A DEFINIR» cotizado como Ivory). Preguntas al taller:
1. ¿Zócalo en todo lado de la mesada contra pared aunque el plano no lo dibuje? Recomendada: sí.
2. ¿La pieza y los laterales del toilette son medida fija o tomada en obra? Recomendada: en obra.
3. ¿Faldón siempre en mesadas de toilette? Recomendada: sí.
4. ¿Si el plano no define material, cotizan con el de la cocina? Recomendada: sí.
**Si no responde:** c11 queda en 91 %.

**Quién decide:** el taller (reglas) y Javi (cuánto se infiere en silencio frente a marcar VERIFICAR).

### planos-02-12-2026 · FEATURE v2 · Varios planos → un solo presupuesto

**Origen:** obra real Mastrodicasa (presupuesto N° 6751, 15/09/2026): 3 planos (baño H, M y C) cotizados en UN presupuesto. Hoy el brief acepta un archivo (`web/src/components/brief/BriefForm.tsx`: `maxFiles: 1`, `multiple: false`) y `_run_dual_read` (`api/app/modules/agent/agent.py`) lee un plano por llamada. El operador tendría que armar 3 presupuestos y el flete saldría 3 veces.

**Propuesta v2:**
- **Front:** dropzone con varios PDF/imágenes (hasta 6), lista de archivos con nombre editable ("Baño H") y orden; "Reemplazar" y "Quitar" por archivo.
- **Lectura:** cada plano se lee por separado con su propio flujo actual (cotas, validación contra SUS cotas, m² impresos, memoria por hash de ESE plano). Se corren en paralelo con límite (2-3) y una falla no frena a los otros: queda avisada en el despiece.
- **Unión:** un solo `dual_read_result` con los sectores de todos los planos, cada uno con `origen_plano` (archivo y página) e ids con prefijo por plano para que no choquen. Nunca se mezclan las cotas de dos planos en una misma validación.
- **Despiece:** agrupado por plano ("Baño H · 7 piezas"); el chat de pieza sabe de qué plano sale.
- **Cálculo:** un presupuesto, un material (la regla de siempre; con varios materiales siguen las familias), servicios sumados (2 piletas integradas + 3 agujeros de apoyo) y **flete una sola vez**.
- **Archivos:** todos en `files_v2` y en Drive.
- **Verificar antes:** qué pasa hoy con un PDF de varias páginas (si solo se lee la primera, entra en este mismo cambio: cada página es un plano).
- **Tests:** 3 planos → 1 despiece con 3 grupos; el mismo plano dos veces se detecta; un plano ilegible + dos buenos → dos grupos y un aviso; flete 1 vez.
- **Hecho cuando:** el caso Mastrodicasa (3 planos) da un presupuesto con 3 grupos, flete una vez y se compara con el N° 6751.

**Quién decide:** Javi (alcance y límite de archivos).

### planos-02-12-2026 · MAJOR · Lectura de planos reales: el lector visual decide las piezas en PDF con texto

**Medido el 02/12** con 11 planos reales del taller (`docs/qa-runs/2026-12-02-planos-escaneados.md`): solo ~2 de 10 dieron piezas razonables. En PDF con texto las piezas las decide el lector multi-recorte (visión); las cotas exactas solo marcan VERIFICAR.

**Hecho:** PR 641 (cota entera "1" = 1,00 m), PR 642 (cotas verticales apiladas en la misma columna se separan, números con m² fuera de los largos, memoria de lecturas con versión). COT 01 pasó de 136×60 + 153×60 a 136×60 + 98×60 (falta 119×60).

**Pendiente (orden recomendado, revisado con una consulta técnica externa):**
1. Set de evaluación con planos reales y el despiece del taller (hoy 2: Marina N° 7209, Mastrodicasa N° 6751). Meta: 40.
2. Armado por cotas también en PDF con texto (el que dio 21/24 en escaneados), aceptado solo si cada medida existe entre las cotas y cierra con los m² impresos; si no, lector viejo.
3. Geometría del PDF (líneas de cota y bordes) para saber qué borde mide cada cota: total vs parcial.

**Casos abiertos:**
- `04.M1920`: pasó de 55×60 a 0×60 tras PR 642 (regresión sin causa todavía).
- `Plano de marmolería 01/02`: los números son trazos, no texto: 0 cotas; deberían ir por el camino de escaneados y salen 909×0.
- Bachas armadas (pileta integrada): el taller agrega piezas propias (120×58, 90×25, 50×10 ×2, 40×50) que no están dibujadas; definir si el sistema las propone desde una regla o las agrega el operador.

**Quién decide:** Javi (prioridad); el set de evaluación necesita presupuestos finales con su plano.

### planos-02-12-2026 · DEUDA-PREGUNTA · "Sin pileta" en un baño sin pileta dibujada

**Caso Marina** (N° 7209): el presupuesto real no cobra pileta. En la prueba el brief decía "Sin pileta ni anafe" (frase mía, no del cliente) y se cobró "Agujero y pegado pileta" ($65.147). Es la regla configurada (`defaults.sin_pileta_cobra_agujero = true`: "sin pileta" a secas = la trae el cliente), no un error del código.
**Pregunta para Javi:** cuando el plano no dibuja pileta y el pedido no la menciona, ¿se cobra algo? Sin mención, hoy el sistema pregunta.

### planos-02-12-2026 · MINOR · Flete y colocación contra presupuestos reales

Caso Marina: flete Rosario $63.000 en el real vs $52.000 en el sistema; colocación $63.142 vs $60.135. Revisar si los precios del catálogo están al día.


### planos-03-12-2026 · MAJOR · Foto de CAD: cocina en L + lavadero + isla (3 opciones de material)

Medido en producción contra un presupuesto real del taller (03/12/2026). Los datos del cliente no se guardan en el repo.

- **Arreglado (este PR):** el recuadro "revestimiento símil madera" de la isla entraba como faldón 0,97 × 0,78 (+0,76 m² de piedra que no existe). Ahora se descarta si el plano nombra un revestimiento (el lateral de isla se conserva).
- **Resuelto (PR "falta cota") · L con un brazo sin cota:** el plano no acotaba el largo del brazo horizontal y el sistema lo inventaba restando cotas de otro eje. Ahora la pata sin cota propia queda en blanco con el aviso "falta la cota del largo en el plano, cargala a mano". Pendiente (no hecho): sugerir el largo por escala del dibujo.
- **Abierto 2 · Zócalos dibujados como barras finas fuera del contorno:** el lector no los detectó (PR #647 solo toma zócalos nombrados en el texto o dibujados pegados a la pieza). El taller cobró 5,22 ml + 2,09 ml. Es decisión de negocio si el zócalo se asume por defecto (5 cm) cuando el plano dibuja las barras sin rotularlas.
- **Cierre (corridas 16 y 17, post #658 y #663):** el lateral de isla (0,71 × 0,90) entra, el falso zócalo de espesor ya no aparece y el revestimiento no entra. Zócalos: lavadero 2,06 ml (taller 2,09), cocina 2,71 ml (taller 5,22) porque falta el brazo horizontal de la L, sin cota en el plano: queda en blanco con aviso y el operador carga su largo (y su zócalo). Pendiente, no hecho: sugerir ese largo por escala del dibujo (riesgo de inventar). Con brief de un solo material, las otras opciones del plano no se crean (el Material único confirmado las desactiva); si el plano debe ganar sobre el brief, es un ajuste aparte.
- **Análisis del brazo horizontal sin cota (corrida 17) · propuesta, no implementada:** se revisó si el largo sale de cotas del plano sin inventar. Cotas leídas: 0,55 · 0,05 · 1,54 · 2,16 · 0,55 · 0,62 · 0,05 · 1,44 · 0,71 · 0,99 · 0,71 · 0,90 · 0,90 · 0,78 · 0,97 · 1,01, y el plano no trae ningún m² impreso. (1) `complete_missing_leg` necesita la superficie impresa de la mesada: acá no hay, y además hoy no corre si una pata ya quedó en blanco. (2) Cotas seguidas por afuera: no hay ninguna que recorra el eje horizontal del brazo; 2,16 y 1,54 son del eje vertical (una por afuera y otra por adentro de la misma pata). (3) `menos`: sin una cota exterior horizontal no hay nada de qué restar. Ninguna combinación de las cotas leídas da el ~1,90 que usó el taller (el único camino es la escala del dibujo). Conclusión: con las cotas del plano el largo NO se puede determinar, así que queda en blanco con aviso (nunca falsear). Propuesta si se quiere sugerirlo: medir el brazo en píxeles contra una cota del mismo plano (escala = 2,16 m / alto en px del brazo vertical), mostrarlo solo como SUGERENCIA en el campo (nunca como valor confirmado), con estado UNANCHORED, aviso con el método y la tolerancia (±5 cm en una foto) y que el operador lo confirme; requiere decisión de negocio sobre aceptar medidas por escala y validar con más planos reales antes de activarlo.
- **Decidido por el taller (03/12) · Pata lateral de isla y pulido interno:** la "patita" de 10 cm es una pata lateral porque ahí va una pared que no cubre esos 10 cm. Es una decisión de diseño: a veces la isla la tiene y a veces no. No hay regla ni fórmula: el pulido interno de esos 10 cm se cobra a ojo (referencia ~$40.000), se decide en el momento. **Consecuencia para el sistema:** NO se infiere sola; es una pieza opcional que carga el operador a mano (pieza + ítem PUL con precio libre).
- **Abierto 4 · Lavadero 1,44 vs 1,49:** el taller sumó los 0,05 dibujados al costado. Decisión del operador, no regla.
- **Abierto 5 · Tres opciones de material:** el plano pide cotizar Prima / Paloma / Travertino; el sistema hace una sola. Se resuelve con "Recotizar con otro material".
- **Infra:** el formulario de producción todavía no acepta JPEG (PR #646); la corrida usó la foto convertida a PDF.

### cierre-27-11-2026 · DEUDA-PREGUNTA · Refuerzo MDF en sinterizados con frentín

**Pregunta para Marina/Javi:** ¿el refuerzo MDF (SKU `MDF`, $167.628, 1 por trabajo) se cobra **automáticamente** cuando hay frentín en Dekton/Neolith/Puraprima/Laminatto, o lo agrega el operador a mano?

**Hoy:** `rules/calculation-formulas.md` lo describe como regla, pero el calculador NO lo cobra solo: solo emite un aviso en el Paso 2 (PR #544). Si la respuesta es "automático", es un ítem MO nuevo en `calculate_quote` (+ opción en el panel para prenderlo/apagarlo).
**Quién decide:** Marina / Javi.

### cierre-27-11-2026 · DEUDA-PREGUNTA · Plazo de entrega: 40 días fijos vs tramos por m²

**Pregunta para Marina/Javi:** ¿el plazo es siempre 30/40 días o varía por m² (20 días hasta 3 m², 30 hasta 6, 40 más)?

**Hoy:** `rules/commercial-conditions.md` dice 40 días "parametrizable" y excepciones por m² (<1 m² 10-15 d · >15 m² 60-70 d); `CONTEXT.md` habla de tiers por m²; `catalog/config.json → delivery_days` tiene `tiers` pero `range_enabled=false` y `default: 30`, así que los tramos no se aplican. Tres fuentes, tres respuestas.
**Quién decide:** Marina / Javi. Cuando se decida: dejar UNA fuente (config) y editarla desde el panel.

### dux-30-11-2026 · ARCHITECTURE · Integrar DUX como fuente de catálogo y precios, y destino de presupuestos (ÚLTIMO paso antes de producción)

**Pedido de Javi (30/11/2026):** dejar de exportar/importar JSON o CSV. Leer materiales, servicios, precios y clientes directo de DUX, y generar los presupuestos aprobados directo en DUX. Va **al final**, cuando el sistema ya funcione bien, como último paso antes de producción. No empezar antes.

**Qué hay:** el handoff técnico completo está en `docs/integraciones/dux-handoff.md` (API REST v2 verificada documentalmente, contrato parcial de `POST /presupuestos`, arquitectura, fases, pruebas y pendientes).

**Reglas que ya están acordadas:**
- La IA interpreta y extrae medidas; **el código calcula**; DUX registra. La IA no fija precios ni impuestos ni aprueba escrituras.
- Primero modo mock / solo lectura. Escrituras reales solo con autorización explícita y una cuenta o procedimiento de prueba acordado (`DUX_MODE=mock`, `DUX_WRITE_ENABLED=false` por defecto).
- Token solo en el backend (gestor de secretos). Nunca en Git, prompts, logs ni frontend.
- Antes de escribir: recuperar el esquema real de `items[]` de `POST /presupuestos` (no está confirmado); no mandar JSON inventado a producción.
- Un presupuesto por versión aprobada; si el POST queda en resultado incierto, reconciliar antes de repetir.

**Bloqueos / pendientes:** plan y permisos de API de la cuenta; sandbox o empresa de prueba; IDs de empresa, sucursal, personal y lista de precios; cómo están cargados servicios, unidades y moneda en DUX; si DUX devuelve el PDF oficial (si no, se conserva el generador propio).

**Dato útil ya relevado (30/11):** los presupuestos finales de D'Angelo salen de DUX (ej. 7254, 6521, 7219, 7220, 7222, 7253). Sirven como respuesta correcta para medir el despiece (ingeniería inversa). En DUX las piezas de faldón entran en los m² de material; en el calculador del sistema el faldón cobra solo mano de obra: regla a definir con Javi.

**Quién decide:** Javi.

### cierre-27-11-2026 · MAJOR · No todas las reglas de negocio viven en el panel /configuracion

**Pedido de Javi:** todas las reglas de negocio deben vivir en una página del panel de configuración.

**Estado verificado (27/11/2026):** el panel edita 13 campos (zócalo/alzada/profundidad, zona de flete, forma de pago, colocación particulares, "sin pileta" cobra agujero, 4 descuentos y umbrales, umbral de merma). `catalog/config.json` tiene ~148 claves y muchas reglas NO son editables desde el panel:
- **En config.json pero sin campo en el panel:** IVA, plazos y tiers de entrega, piezas por viaje de flete en edificio (`building.flete_mesadas_per_trip`, 6), mínimo de colocación (`colocacion.min_quantity`), listas de familias (sintéticos/sinterizados/merma), tamaños de placa, alias de materiales y zonas, datos de empresa.
- **Claves duplicadas o sin uso que confunden:** `building.discount_percentage` y `building.discount_min_m2` no las lee el código (manda `discount.building_*`); `ai_engine.*`, `company.*`, `iva.percentage` y otras figuran sin lectura detectada. Editar una clave muerta no cambia nada.
- **Hardcodeado en el código (no está ni en config):** MO de edificio ÷ 1.05; regrueso 0,05 m² por ml; "Negro Brasil nunca lleva merma"; default Gris Mara = Extra 2; tolerancia Paso 1→Paso 2 `max(0,05 m²; 2 %)`; tolerancias de validación (±1 / ±2 pesos); rango válido de descuentos (1-50 %); orden de precedencia de descuentos (manual > arquitecta > edificio > cantidad).
**Plan:** (1) borrar las claves muertas/duplicadas; (2) mover los hardcodeados a `config.json` con su default actual; (3) sumar al panel las que tienen sentido de negocio (IVA, plazos, flete por viaje, mín. colocación, MO edificio). Una PR chica por grupo.


### sprint-2/paso-1-brief-upload (PR #457) · MINOR · Cobertura E2E parcial de validaciones

**Detectado:** audit independiente PR #457, 06.05.2026, NICE-TO-HAVE 2.

**Descripción:** El mock client `createDraftQuote` implementa 6 validaciones client-side (PDF mime, PDF 20MB, photos count <=5, photo mime, photo 5MB, brief 2000 chars). Los tests E2E cubren 3 de 6 validaciones. Faltan tests para:
- Foto > 5MB rechaza con error
- Brief text > 2000 chars rechaza con error
- Más de 5 fotos rechaza con error

**Impacto:** Las validaciones SÍ funcionan en el código (verificado en audit). Solo no hay tests E2E que prevengan regresiones futuras.

**Plan:** agregar 3 tests E2E faltantes en Sprint 5 (sprint-5/qa-e2e-suite) o como tarea preventiva en cualquier PR posterior que toque el flujo de archivos del paso 1.

### sprint-2/chrome-refactor (PR #456) · MINOR · Inline styles heredados

Detectado en audit independiente PR #457 NICE-TO-HAVE 5. Inline `style={{...}}` en algún componente del chrome shell. Cleanup: Sprint 5.

### sprint-2/paso-2-contexto (PR #458) · MINOR · Mock streamChat incompleto

**Detectado:** audit independiente PR #458, 06.05.2026, NICE-TO-HAVE 1.

**Descripción:** El mock client `streamChat()` en `web/src/lib/v2/api.ts` solo emite 3 event types: `text`, `done`, `error`. El SSE spec real del backend (verificado en `docs/handoff-context/sse-spec.md`) tiene 7 event types totales:

- `text` ✅ implementado
- `done` ✅ implementado
- `error` ✅ implementado
- `action` ⚠️ falta
- `context_analysis` ⚠️ falta
- `dual_read_result` ⚠️ falta
- `zone_selector` ⚠️ falta

**Impacto:** El mock chat de Sprint 2 funciona correctamente para conversación básica. Pero cuando se conecte al backend real en `sprint-3/api-integration`, el `useChatScoped.send()` actual NO maneja los 4 event types adicionales — la respuesta de Valentina puede perder información si el backend emite alguno de esos types.

**Plan:** durante `sprint-3/api-integration`, extender el switch del `useChatScoped.send()` para los 4 event types adicionales según el shape definido en `docs/handoff-context/sse-spec.md`. Es PR de bajo costo (extender un switch existente).

### sprint-2/paso-2-contexto (PR #458) · MINOR · Campos del contexto PRES-018 con valores divergentes

**Detectado:** Claude for Chrome visual check del PR #460, 12.05.2026.

**Descripción:** Algunos campos del contexto del PR #458 muestran valores en distintos elementos respecto del spec del Master §13:

- Regrueso muestra "frontal · 4 cm" en el campo (spec: "4,98 ml")
- Superficie 6,50 m² aparece en header/topbar pero NO como campo del formulario
- Descuento "-5%" aparece en banner Valentina, NO como campo del formulario
- Tomas: banner menciona "TOMAS automático" pero NO hay campo con valor "2"

**Impacto:** cosmético. Los datos están presentes, distribuidos en elementos visuales distintos. No afecta funcionalidad ni cálculo.

**Plan:** revisar y alinear con spec del Master §13 en `sprint-3/paso-3-despiece` (cuando se toque el contexto reabierto) o en `sprint-5/cleanup-deuda`.

### sprint-3/extract-calc-contracts (PR #461) · MINOR · Cifras canon Master §13 no reproducibles desde calculator.py

**Detectado:** PR #461 audit de calculator.py 2258 LOC, 2026-05-13.

**Descripción:** USD 2.184 (Cueto-Heredia) y ARS 660.890 (Pereyra) del Master §13 son design references, no reproducibles ejecutando `calculator.py` con catálogo vigente. Confirmado por audit independiente.

**Decisión:** decisión D híbrida — mockups visuales mantienen las cifras, mocks-first y tests usan outputs reales del motor (`calculator-examples.md`). Master §13 actualizado para clarificar.

---

### sprint-3/extract-calc-contracts (PR #461) · MINOR · 2 reglas Master §16 no implementadas en calculator.py

**Detectado:** PR #461 audit, 2026-05-13.

**Descripción:** Master §16 declara 7 reglas; calculator.py implementa 12 reglas reales documentadas en `calculator-rules.md`. 2 reglas declaradas en Master NO están implementadas:

1. Redondeo a múltiplos comerciales (ej: Negro Brasil debe ser entero)
2. Conversión USD↔ARS automática

**Impacto:** ninguno funcional hoy. El motor opera en monedas nativas (USD para material caro como Negro Brasil/Silestone; ARS para servicios locales) sin conversión cruzada.

**Plan:** evaluar si implementar en Sprint 5 o si el approach actual (no conversión) es el correcto. Decidir con Javi al planear demo Marina.

---

### sprint-3/extract-calc-contracts (PR #461) · MINOR · validate_quote no es tool exportado de Valentina

**Detectado:** PR #461 audit, 2026-05-13.

**Descripción:** Master menciona `validate_quote` como tool de Valentina. En realidad:

- Tools exportados de Valentina (`agent.py:1212-1221`): `list_pieces` + `calculate_quote` (entre otros), NO `validate_quote`.
- `validate_quote` es función interna del módulo `validation_tool.py` (`validate_despiece`), no expuesta como Anthropic tool.

**Impacto:** ninguno hoy. El doc `tools/validate_quote.md` aclara este punto explícitamente.

**Plan:** si en el futuro se quiere exponer validación como tool a Valentina, registrar como feature nueva.

---

### sprint-3/extract-calc-contracts (PR #461) · MINOR · Motor calculator.py es 2258 LOC, no 360

**Detectado:** PR #461 audit, 2026-05-13.

**Descripción:** El spec del task mencionaba "calculator.py ~360 líneas". El motor real es 2258 líneas + spans multiple files del módulo `quote_engine/`. Cosmético, ya documentado en `calculator.md`.

**Plan:** ninguno — solo registro para futuras estimaciones de scope.

---

### sprint-3/api-integration (PR #464) · ARCHITECTURE · 6+1 funciones siguen en mock (B3 incremental)

**Actualización (diciembre 2026):** con backend real configurado ya no se usa ningún mock. Lo que no tiene endpoint (`updateContextForQuote`, `regenerateDespiece`, `triggerCalculation`, `applyAutoFix`, `getDashboardKpis`, resumen de Valentina, auditoría, traza y diff del PDF) pasa por `web/src/lib/api/unavailable.ts`: falla o vuelve vacío. Contexto y piezas ya van contra el backend.

**Detectado:** FASE 1 PR #463 + confirmado en FASE 1 PR #464, 2026-05-14.

**Descripción:** el backend es agent/chat-centric, no REST-CRUD. Solo 3 funciones mapean limpio a endpoints REST y se wirearon contra real: `streamChat` (`POST /api/quotes/{id}/chat`), `listQuotes` (`GET /api/quotes`), `getQuoteMetadata` (`GET /api/quotes/{id}`). Las siguientes **NO tienen endpoint REST equivalente** y quedan en mock con el feature flag activo:

- `getContextForQuote` / `updateContextForQuote` — el contexto vive en `quote_breakdown` + el SSE `context_analysis`, no hay GET/PATCH dedicado.
- `listPiecesForQuote` / `updatePieceForQuote` / `addPieceForQuote` / `deletePieceForQuote` — piezas embebidas en `quote_breakdown.dual_read_result`, side-effect del agent. (Editables vía `PATCH /api/quotes/{id}` con `pieces[]`, pero sin GET/POST/DELETE dedicados.)
- `regenerateDespiece` — `POST /api/quotes/{id}/regenerate` existe pero regenera **PDF/Excel**, no piezas.
- `getDashboardKpis` — no existe (los KPIs dependen de m²/actividad que el listado real no expone).
- `getValentinaBriefSummary` — no existe.

**Plan Sprint 4/5:** A) refactor frontend a chat-centric (derivar context+pieces del SSE + `quote_breakdown`); B) backend agrega endpoints REST (viola "no tocar backend"); C) híbrido.

---

### sprint-3/api-integration (PR #464) · MAJOR · createDraftQuote queda en mock SIN hide — paso-1 rompe en modo real

**Actualización (diciembre 2026):** resuelto. `createDraftQuote` va contra el backend real (`POST /quotes` + `POST /chat`).

**Detectado:** FASE 1 PR #464, 2026-05-14.

**Descripción:** el real `POST /api/quotes` crea un **draft vacío** (`{id}` only, sin brief/archivos) — el procesamiento del brief ES el chat stream (multipart), no la creación. El mock `createDraftQuote({planFile, photos, briefText})` no mapea. Queda en mock. **Consecuencia con flag real activo:** el paso-1 (`/quotes/new` → BriefView) crea quotes mock cuyo `id` (PRES-2026-018) NO existe en el `listQuotes` real → navegar a `/quotes/PRES-2026-018/contexto` mostrará un 404 o quote distinto. Javi aceptó romper parcial (sistema no se usa todavía).

**Plan Sprint 4:** `sprint-4/paso-1-real` — rebuild BriefView para el flow real 2-fases (`POST /quotes` shell + `POST /chat` multipart con `dual_read_result`).

---

### sprint-3/api-integration (PR #464) · MINOR · Schema gaps degradados con em dash

**Detectado:** FASE 1 PR #464, 2026-05-14.

**Descripción:** el listado/detalle real no expone `m2`, `lastActivityDays`, `daysToExpire`. El adapter en `real.ts` los degrada a `"—"` (em dash, no 0) — `toLocaleString` sobre un string devuelve el string, así que la tabla muestra "— m²" sin romper. `clientFull`←`client_name`, `currency/amount`← `total_usd>0 ? USD : ARS`. `getQuoteMetadata` intenta derivar `m2` de `quote_breakdown.dual_read_result.sectores[].m2_total`, fallback "—".

**Plan Sprint 4:** `sprint-4/derive-fields` (mejorar adapters) + `sprint-4/dashboard-kpis` (calcular KPIs client-side derivando del listado real).

---

## Decisiones de arquitectura

### sprint-3/api-integration · Auth client-held vs SSR fetch en Server Components

**Detectado:** smoke real CFC 2026-05-14 — `/quotes/{id}/contexto` crasheaba en el 100% de las quotes reales.

**Causa raíz:** tensión entre la auth del PR #463 (Opción 1 · client-side gate: localStorage + cookie httpOnly del browser) y los **async Server Components** que fetchean recursos protegidos (`/quotes/[id]/layout.tsx` hace `await getQuoteMetadata()`). La cookie httpOnly solo existe en el browser; el Server Component corre en Node SSR **sin** cookie jar → el fetch real devuelve 401 → `throw` → "Application error" con digest por-request. (El dashboard `/` NO crasheaba porque `DashboardView` es client component → su fetch corre en el browser con la cookie.)

**Fix aplicado (PR #464 fix-up #1):** `getQuoteMetadata` real con try/catch. En SSR (`typeof window === "undefined"`) devuelve un header placeholder ("—") en vez de throw → el chrome rendea, la navegación funciona, el contenido client-side trae datos reales. Client-side los errores se propagan normalmente.

**Plan Sprint 4 (`sprint-4/ssr-auth`):** traer la metadata real en SSR. Dos opciones:
- A) Client-ify `/quotes/[id]/layout.tsx` (useEffect → browser tiene cookie). Simple, requiere loading skeleton.
- B) Route handler proxy server-side que use `next/headers cookies()` para forwardear la cookie a Railway. Preserva SSR, pero acopla la capa real a API server-only.

**Regla operativa (Sprint 3+):** cualquier función de `real.ts` que pueda llamarse desde un Server Component debe tener **fallback gracioso para SSR** (return placeholder, no throw). Verificar en code review. El audit de código y los E2E (mock) NO atrapan esto — solo el smoke real.

### sprint-3/auth · auth gate via `NEXT_PUBLIC_REQUIRE_AUTH` (no `NEXT_PUBLIC_API_URL`)

**Fecha:** 2026-05-13.

**Contexto:** el `auth_token` del backend es una cookie httpOnly scoped a `railway.app`. El frontend vive en `vercel.app` (cross-origin, PR #322). Ni el JS del cliente ni el middleware edge de Vercel pueden leer esa cookie → un middleware edge que gatee por `auth_token` produce loop infinito (documentado en `web/src/middleware.ts`).

**Decisión route-protection:** client-side gate (`AuthGuard`) — la sesión se trackea en `localStorage`; el enforcement real lo hace el backend con 401. (Recomendado por PR #322.)

**Decisión sobre el flag de activación:** se usa un flag **dedicado** `NEXT_PUBLIC_REQUIRE_AUTH`, NO `NEXT_PUBLIC_API_URL`. Razón: `NEXT_PUBLIC_API_URL` ya estaba seteada a `http://localhost:8000` (dummy) en `playwright.config.ts:42` desde Sprint 2 — reusarla para gatear auth rompía los 48 E2E previos (todos redirigían a `/login`).

Dos flags ortogonales:

| Var | Controla |
|-----|----------|
| `NEXT_PUBLIC_API_URL` | mock vs real backend (gestionado por `sprint-3/api-integration`) |
| `NEXT_PUBLIC_REQUIRE_AUTH` | auth on/off (este PR) |

Para activar auth en prod: setear `NEXT_PUBLIC_REQUIRE_AUTH=true` en las env vars del proyecto Vercel.

### v2 NO compila Tailwind utilities · decisión + deuda

**Detectado:** visual check PR #463, 2026-05-13.

**Estado actual:** el proyecto tiene `web/tailwind.config.ts` pero **NO tiene directivas `@tailwind` en ningún archivo CSS**. Resultado: las utility classes (`flex`, `min-h-screen`, `items-center`, `font-serif`, `italic`, `rounded-md`, `bg-accent`, `text-ink`, `px-3`, etc.) **NO se generan en el CSS bundle — son dead no-ops**.

**Patrón v2 que SÍ funciona** (verificado en `DashboardView`, `ContextView`, `Sidebar`):

1. Clases legacy de `operator-shared.css` (`.btn primary`, `.input`, `.eyebrow`, `.nav-i`, `.kpi-card`, `.etable`, etc.)
2. Inline `style={{}}` para layout (`display: flex`, `minHeight`, etc.)
3. CSS vars del design system (`var(--bg)`, `var(--ink)`, `var(--accent)`, `var(--serif)`, `var(--mono)`, `var(--r-md)`, etc.)

**Componentes que YA usan utility classes muertas** (deuda latente — no rompen hoy por respaldo inline o herencia de operator-shared.css):

- `DashboardView` (algunas classes Tailwind ignoradas)
- Root layout `<body className="bg-bg text-ink">` (no aplica — el bg real lo da operator-shared.css)
- (otros TBD si se hace pasada de cleanup)

**Opciones para Sprint 5:**

- **A) Pasada de cleanup:** eliminar todas las utility classes muertas del v2, estandarizar inline styles + clases legacy.
- **B) Agregar directivas `@tailwind` al pipeline:** activaría TODAS las utilities de golpe → requiere QA visual completo (clases hoy no-ops empezarían a aplicar, potencialmente rompiendo el diseño actual).
- **C) Híbrido:** configurar Tailwind con cherry-pick de utilities específicas vía `corePlugins`.

**Decisión pendiente:** Sprint 5 cleanup, o cuando se haga refactor del design system.

**REGLA OPERATIVA para PRs en curso (Sprint 3+):**

- ❌ NO usar Tailwind utility classes en componentes nuevos del v2.
- ✅ USAR clases legacy de `operator-shared.css` + inline `style={{}}` con CSS vars.
- ✅ Visual check vía Claude for Chrome **OBLIGATORIO** para todo PR con UI nueva (el audit de código + tests E2E NO detectan layout roto por utilities muertas).

### sprint-3/auth (PR #463) · MINOR · `body { min-width: 1440px }` global descentra páginas standalone

**Detectado:** screenshot verificado por Claude Code durante el refactor visual del PR #463, 2026-05-13.

**Descripción:** `operator-shared.css` tiene `body { min-width: 1440px }` global. En viewports <1440 cualquier página standalone se renderiza **descentrada** — el body es 1440px wide aunque el viewport sea menor, el contenido se centra dentro del body y aparece off-center respecto al viewport real.

**Impacto:** `/login` standalone lo sufría antes del fix. Otras páginas standalone potencialmente igual. El dashboard y rutas con chrome shell completo no lo notan porque el chrome ≥1440 ya define su layout.

**Fix aplicado en /login (commit 64a8e04):** `.login-root` con `position: fixed; inset: 0` → fija al viewport real, no al body con min-width global. Sin tocar operator-shared.css.

> Nota: este hallazgo **solo lo detecta un visual check / screenshot** — los E2E y el audit de código pasan igual con la card descentrada. Refuerza la regla operativa del ADR de Tailwind (visual check obligatorio para UI nueva).

**Plan Sprint 5:** decidir entre:

1. Eliminar el `min-width` global de operator-shared.css (requiere QA visual del chrome).
2. Mover el `min-width` a un contenedor específico del chrome shell.
3. Documentar como "operator es desktop-only intencional, mobile es excepción".

---

## sprint-3/paso-4-calculo (PR #465 fix-up #2) · ARCHITECTURE · Target del producto refinado · 14" notebooks

**Detectado:** Audit visual de designer CFC sobre paso-4 + aclaración Javi 11.05.2026.

**Decisión arquitectónica:**

- Target real del producto: solo desktop, hasta pantallas 14" (MacBook Pro 14" y notebooks Windows 14").
- Mobile (375-768): OUT del scope.
- Tablet/iPad: OUT del scope.
- Viewport mínimo soportado: 1200px.
- Notebooks 14" Windows con viewport ~1366: tabla puede tener scroll horizontal **interno**, pero la página entera no.
- Monitores ≥1440: cap a 1440 centrada (preserva comportamiento auditado en 1920 con margen lateral).

**Cambios técnicos (commit fix-up #2):**

- `operator-shared.css §.page`: `min-width: 1200px; max-width: 1440px; width: 100%` (antes: `min-width: 1440; width: 1440`).
- `operator-shared.css §body`: `min-width: 1200px` (antes 1440).
- `operator-shared.css §.chat`: `position: fixed; right: 24px; top: 24px; bottom: 24px; width: 480px; z-index: 100` (antes: `position: sticky` dentro de grid 2-columnas). Drawer ahora es overlay puro, NO comprime el main content. Aplica a calculo Y despiece (CSS compartido).
- `operator-shared.css §.etable`: `overflow-x: auto; overflow-y: hidden` (antes: `overflow: hidden`). Scroll horizontal interno cuando el grid de columnas excede viewport, sin scrollear la página entera.
- `CalculoView.tsx` y `DespieceView.tsx`: `gridTemplateColumns: "1fr"` siempre (antes: `chatOpen ? "1fr 480px" : "1fr"`). El chat ya no ocupa columna en el grid.
- `docs/handoff-design/design_files/operator-shared.css`: sync byte-identical con frontend.

**Evolución de regla operativa:**

- **ANTES:** `operator-shared.css` byte-identical vs handoff = regla absoluta inmutable.
- **AHORA:** `operator-shared.css` se modifica con decisión arquitectónica documentada (handoff queda como referencia histórica del Sprint 1; ambos se mantienen byte-identical entre sí, pero pueden evolucionar juntos).

**Lección operativa nueva — bugs de CSS compartido:**

El bug del chat drawer existía en paso-3-despiece desde el Sprint 3 día anterior pero nadie lo había detectado (audit CFC focalizó solo paso-4). Lección: bugs de CSS compartido se atrapan en CSS compartido, no en wrappers por componente. Fix correlativo (1 cambio en CSS + N containers) es más limpio que N fixes scoped por componente. Este es el 11° hallazgo del Sprint 3 atrapado por gates específicos — patrón FASE 1 antes de implementar paga dividendos incluso en fix-ups de fix-ups.

**Razón:**

El handoff fue diseñado asumiendo desktop ≥1440. El target real (operador usando MacBook 14") cambia ese supuesto. Las reglas se revisan cuando los supuestos subyacentes cambian.

---

## sprint-3/observability-per-row (PR #466 fix-up #1) · DEUDA · AuditTray responsive <1440px

**Detectado:** Visual check CFC post fix-up #1.

**Situación:**

- AuditTray funciona perfecto en target del producto (MacBook 14" para arriba · 1440+).
- A 1366×768 (notebooks Windows 14"): Col 3 (EVENTOS EN SESIÓN) muy truncada incluso con ellipsis + tooltip aplicado en el fix-up.
- A 1200×800: overflow horizontal del documento (las 3 columnas `1fr 1fr 1fr` no entran).

**Decisión:** OUT del scope Sprint 3. Target del producto es MacBook 14" para arriba; viewports <1440 están fuera del target oficial.

**Si en uso real se amplía target a Windows 14"/1366:**

- Opción A: breakpoint @ ≤1440px que colapse Col 3 en accordion ("ver eventos →").
- Opción B: stack vertical en viewports <1440 (1 columna apilada).
- Opción C: ellipsis + tooltip más agresivo en todas las columnas.

**Estimación si se aborda:** 3-5h Claude Code (sub-PR Sprint 4 `sprint-4/audit-tray-responsive`).

---

## Resueltos

### planos-02-12-2026 · Corte 45 = doble de los metros de faldón (decidido)
Javi lo confirmó el 02/12 con el presupuesto real N° 6751 (faldón 3,79 ml → corte 45 7,58 ml). Ya era lo que hacía el calculador; quedó en `docs/reglas-de-negocio.md`.


- **(parcial)** El issue Sprint 2 "operator-shared.css con min-width: 1440px global rompe layouts <1440" queda **mitigado** por el fix-up #2 del PR #465 (min global ahora 1200, no 1440). El plan Sprint 5 (eliminar `min-width` global) sigue pendiente como mejora futura si target se expande a tablet/mobile.

### planos-03-12-2026 · Opciones de material: un presupuesto por opción (decidido)
Javi 03/12: el plano que pide «opción 1/2/3» genera presupuestos DISTINTOS e independientes (id, cálculo y PDF propios), sin `parent_quote_id` (borrar uno no borra los otros); se agrupan con `comparison_group_id` y se ven con el selector «Variantes» actual, sin cambiar la UI. Se crean solos tras el primer cálculo (`material_options.py`). Una opción fuera del catálogo no se procesa.


**Limitaciones conocidas de las opciones de material (menores, no bloquean):**
- Las opciones se calculan con `calculate_quote` directo, sin el postproceso del agente (`_paso2_rendered`, guardrails). Abrirlas deja el chat vacío; no copian `pieces`/`sink_type`/`notes` como `derive-material`.
- Son `obra_material`: el botón «PDF comparativo» queda oculto y `/compare/pdf` busca por `parent_quote_id`, no por grupo.
- `/compare` con `comparison_group_id` ignora variantes hechas por `derive-material` desde una opción.
- Falsos positivos residuales del detector («opción 1: …» que no es un material) terminan en un aviso «no procesadas», sin crear nada.
- Si la creación falla a mitad, el aviso de «no procesadas» puede repetirse en el siguiente cálculo (no duplica presupuestos).

**Limitaciones menores del editor de líneas del cálculo (paso 4):**
- Si el operador tipea justo después de un Tab mientras el guardado anterior sigue en curso, esos caracteres se descartan (el input es `readOnly` durante el guardado).
- Un valor menor a 0,00005 se muestra como «0» (formato a 4 decimales).
## Paso 4 · correcciones a mano (notas de revisión PR #659)
- Un segundo `PATCH /options` seguido del primero pierde la marca «se perdieron tus correcciones» (`edits_discarded` da False): el aviso solo se ve tras el primer cambio.
- `calc_edits` descartado conserva `base` y `edits` (peso en el JSON del breakdown) hasta la próxima corrección.
- Cambiar el despiece descarta las correcciones sin cartel posterior.

## Paso 4 · presupuesto enviado (notas de revisión PR #655)
- Bloquear la edición de un presupuesto ENVIADO devuelve 409 `presupuesto_enviado`; el editor lo explica, pero no dice dónde se vuelve a «Generado» en la UI (el operador debe saber que existe esa transición).
- `ApiError.code` ahora trae el `detail` del backend en editar/deshacer línea; el resto de los endpoints del cálculo todavía muestra solo `HTTP <status>`.

## Revisión del plano de Silvina Paloma (03/12/2026)
- **Zócalos dibujados sin texto (decidido 03/12, revierte #666):** una barra dibujada sin texto entra como zócalo de 5 cm (VERIFICAR); si su lado no tiene cota, entra con largo 0 para completar a mano y no se cotiza hasta entonces. Costo aceptado: en ECIC vuelven los zócalos de más (10-11 contra unos pocos reales en r50/r51), que el operador borra. Alzadas y faldones siguen necesitando texto.
- **Lavadero 1,44 vs 1,49 del taller:** no se suma el 0,05 dibujado al largo de la mesada. En el mismo plano el taller sumó 5 cm en el lavadero y restó 5 cm en el brazo vertical (1,56 contra 2,16 − 0,55 = 1,61): es criterio del taller, no una cota. El zócalo del lavadero el taller lo hizo de 4 cm; el default es 5.
- **Brazo horizontal de la L (sin cota de largo):** queda en blanco con aviso (no se inventa, ver #665); el aviso ahora dice que va sin la esquina del tramo 1. La pantalla de despiece lo muestra como «0» + VERIFICAR (`_serialize_dual_read_to_pieces`) y el total (3,42 m²) no lo incluye; la web debería mostrar «—» en vez de «0».
- **Opciones de material en plano en una sola línea:** si el texto transcripto trae «_ opción 1: A _ opción 2: B» el nombre quedaba con «_» al final (corregido en la revisión); «TRAVERTINO» es ambiguo en el catálogo (mármol clásico/rústico/turco, Laminatto): la opción puede salir en «no procesadas».
- **Faldón lateral de isla:** se cobra como pieza (71×90) y es correcto (el taller cobra pata 90×71); el nombre «Faldón» es solo la etiqueta del despiece. La tira de 10 cm y su pulido siguen siendo decisión del operador.
- **Medición en producción tras #670 (r70, 03/12):** Leo: 3 zócalos, 8,01 ml × 10 cm, igual al taller. ECIC: 8 zócalos, 16,1 ml con los 2 baños, contra 15,1 ml del taller (antes de #670 eran 12,8 ml). Sobra el zócalo de la galería (2,5 ml) y el alto sale 5 cm en todo, cuando el taller usó 15 cm en baños y lavadero y 7 en cocina. Silvina: 3 zócalos de 3,33 ml más el del brazo en 0; falta el trasero del lavadero (1,44), que tiene barra dibujada.
- **Zócalo trasero del lavadero de Silvina (probado y revertido, #672 → #673):** el prompt agregó que la barra puede estar separada del contorno y que el largo se toma del lado opuesto. En r80 Silvina leyó el 1,44 en las 2 corridas, pero Leo sumó un zócalo falso de 4,37 en el frente de la U (11,08 ml contra 8,01) y una corrida de Silvina armó el brazo con 0,99 (cota de la isla). Se revirtió. Si se reintenta, la regla del lado opuesto tiene que excluir los lados libres (frente) y medirse en varias corridas de Leo.
- **Zócalos calculados por código + armado de piezas en Sonnet 5.5 (03/12):** el modelo solo dice de qué lado está la barra (trasero/cabecera); el largo lo calcula el código (trasero = largo del tramo + la esquina, cabecera = ancho, frente se descarta). El armado de piezas pasa a `PLANOS_MODEL=claude-sonnet-5-5` (el agente sigue en `ANTHROPIC_MODEL`). Banco (`scripts/bench_planos.py`, 2+ corridas): Silvina exacto (2,78 m², 5,32 ml); ECIC 9,34 m² (−2 %), zócalo +0,3 a +0,9 ml; Leo 4,19 m² exacto, zócalo 8,01 o 6,81 (falta el trasero del tramo 2 en la mitad de las corridas); Miriam sin zócalos en 12 de 13 corridas (1 corrida agregó 4,95 ml de zócalos que el plano no tiene). Sonnet 5.5 no acepta `temperature=0`: hay variación entre corridas. La etapa 1 (`vision_cotas`) sigue en `ANTHROPIC_MODEL` y no se midió en 5.5.
- **Banco con planos con texto (03/12):** el banco suma Marina y los baños H/M/C de Mastrodicasa (PDF de CAD, lector de varios recortes). Marina sale exacto (0,79 m²). Mastrodicasa sale mal en las 2 corridas: H 2,0×0,6 (taller 1,76 m², faldón 165×25 y zócalo 0,45), M 1,8×0,6 (taller 1,59 m²), C 1,0×0,6 (taller 0,53 m²); ningún faldón ni zócalo. Causa probable: `extract_cotas_from_drawing` no levanta las medidas en cm del plano (120, 45, 104…) y solo pasa números de referencias y rótulos (1, 2, 3…, 0,6, 1,25, 1,8, 2,0), así que el lector arma la mesada con esas cotas. Sin arreglar.
- **PDF con texto → armado de piezas (03/12, resuelve lo anterior):** el extractor ahora lee planos acotados en cm (enteros de 2-3 cifras que dominan sobre los decimales; los decimales sueltos se descartan como rótulos) y el texto girado en sentido horario (antes «45» salía «54»). Los PDF con texto y sin planilla pasan primero por el armado de piezas (Sonnet 5.5) con las cotas del texto; si no arma, sigue el lector de recortes. Banco: Mastrodicasa H/M/C 1,20×0,45 / 1,04×0,45 / 1,17×0,45, iguales a la mesada del taller; Marina exacta en 9 de 10 corridas (1 armó 1,00×0,27 + 0,92 en blanco). Pendiente: los faldones de Mastrodicasa no salen (las leyendas «faldón», «zócalo 40cm» no llegan como notas: `extract_specs_from_table` devuelve palabras sueltas), y el lector de recortes queda solo como respaldo. Sin presupuesto real, en COT_01 el armado da los 2,12 m² que dice el plano (recortes: 1,40) y en mesada-1 arma la L de 3,56 (recortes: 0,81).

## Lectura de planos: respaldo cuando fallan las regiones
- Con `multi_crop` activo, un plano donde fallan todas las regiones ahora corre además el lector viejo de dos modelos (llamadas pagas extra, solo en el camino de falla).
- El despiece armado a mano tras una lectura fallida usa el ambiente que pida la pieza o el del presupuesto; si ninguno lo dice (hoy la pantalla no lo manda), queda en cocina.

- Precios de IA: un modelo Fable/Mythos (u Opus 4/4.1) se registra al precio de Sonnet 4.6, o sea de menos; el tope mensual y el del banco contarían menos (revisión del PR 847).
- El loop principal del agente no sube `max_tokens` para modelos que siempre razonan: con uno puesto en `OPUS_MODEL`, una respuesta podría cortarse.
- `bench_planos.py`: el tope reserva un intento por llamada; los reintentos automáticos del SDK no se cuentan.

## Recotizar con otro material: lo que todavía se puede perder
Los presupuestos calculados desde ahora guardan lo pedido (descuento, m² de la obra, fletes, pulido, buña, faldón recto, modelos de pileta). En los anteriores se lee de la MO y de `edificio_total_m2`; esto no se puede recuperar:
- Descuento que coincide con el automático (arquitecta / cantidad): no se sabe si fue a mano. Se copia y, si cambia la moneda, se avisa.
- Varios modelos de pileta donde alguno no estaba en el catálogo: se toma el primero para todas.
- Colocación, anafe o flete sacados por chat (`patch_quote_mo`) antes de este cambio: vuelven a cobrarse.

Pendiente, también en presupuestos nuevos:
- `quote.pieces` (web) manda sobre el cálculo: si el chat recalculó con otras piezas, se derivan las viejas.
- Lo sacado con `patch_quote_mo` ya no vuelve en un recálculo (`mo_quitados`). Quedan afuera de esto:
  - Lo sacado sin `patch_quote_mo` (el modelo recalcula sin el ítem, o se sacó antes de este cambio) puede volver.
  - `patch_quote_mo` sacando la pileta deja el producto: solo se anota el renglón de mano de obra.
  - Pedirlo de nuevo en el chat solo se reconoce como orden corta («agregá el anafe», «poné 2 fletes», «con flete»).
    Cualquier otra frase lo deja afuera y el presupuesto avisa que no se volvió a cobrar.
- Cantidad de fletes por chat: «un flete más» deja la cantidad anterior.
- Recálculo por chat: las tomas no se arrastran (`tomas_qty` no se guarda en el desglose).
- La tarjeta de despiece armada desde piezas de la web ignora `m2_override` (sin comprobar en la confirmación).

## Cobrado contra despiece confirmado (aviso COBRADO_DISTINTO): qué no cubre
- Solo compara si hay `verified_measurements` y `piece_details`. No hay aviso en: presupuestos sin despiece confirmado, derivados («Recotizar con otro material») y hermanos por ambiente (no heredan la confirmación), edificios del flujo `paso2_calc`, y «solo productos».
- Compara medidas, no nombres: dos piezas intercambiadas de igual medida, o una confirmada reemplazada por otra de la misma medida, no se notan. Lo cobrado de más (piezas agregadas) no avisa.
- Una tira partida o unida (mismo fondo y mismo largo total) se da por buena; una pieza agregada cuyos largos sumen justo lo perdido la taparía.
- Con m² de planilla solo se compara la superficie total de las mesadas: un zócalo perdido no se ve.
- Faldón/frentín y regrueso: se comparan metros contra la mano de obra, no el alto ni los m². No se miran si hay correcciones a mano del cálculo, ni el regrueso después de cambiarlo en Opciones.
- Pileta, anafe y tomas no se miran acá (pileta y anafe los ve `_check_servicios_confirmados`).
- `PATCH /options` recalcula desde `dual_read_result`, que no tiene lo que la confirmación agrega (alzada derivada, ediciones enviadas en la confirmación): esas piezas se dejan de cobrar. El aviso lo detecta; el recálculo no se arregló.
- La severidad se edita como las demás (`vigia.severidad` en el catálogo `config`; no hay campo en /configuracion). Apagar el vigía (`vigia.activo`) también apaga este aviso, aunque la ayuda de ese campo diga «nunca bloquea nada».


## Cobrado contra confirmado: detalles menores (revisión del PR 850)

- Recalcular borra la confirmación y el mismo aviso se vuelve a pedir (igual que los otros avisos del vigía).
- Dos materiales por sector en un mismo borrador: al calcular uno, avisa que las piezas del otro no se cobran.
- Zócalo partido más un zócalo agregado después de confirmar: a veces avisa de más (se confirma y sigue).

## Recalcular desde Opciones

- Parte de la lectura del plano más la alzada y las patas confirmadas que se están cobrando. Cualquier otra
  pieza que el chat haya cobrado distinto de la lectura vuelve a la lectura (como antes; lo avisa «cobrado
  contra confirmado»).
- Si el despiece ya tiene una pata en un sector y al confirmar se armaron más, las de más no se suman (como antes).
- Releer el plano sobre un presupuesto confirmado puede traer la alzada como zócalo de otro largo, y sumarse a
  la que ya se cobraba.

## Avisos de m² de menos y de conflicto de lectura

- Los m² del despiece no cuentan frentín ni regrueso: si el total impreso los incluye, pide confirmar de más.
- Un alto de zócalo en conflicto corregido por el chat o desde Contexto puede seguir pidiendo confirmación.
- Cambiar solo el nombre o la cantidad de una pieza apaga su aviso de conflicto.

## Avisos de plano sin leer y plano reemplazado

- No piden confirmar: solo se muestran en Despiece y Cálculo.
- Una segunda foto de plano (no PDF) que no se mide no se avisa: no se distingue de una foto del lugar.
- «Se cargó un plano de nuevo» también sale si el archivo nuevo no era un plano (una captura): las medidas confirmadas se borran igual.
- Si la lectura de fondo falla por completo, el aviso de páginas no se guarda (se ve el de lectura fallida).
- Un PDF de 2 páginas rechazado por el chat ya borraba lo confirmado antes del rechazo; no se cambió.

## Planos de varias páginas

- Se lee hasta «Páginas de un plano que se leen» (6). Un PDF más largo: el chat lo rechaza; desde afuera sigue el camino de edificio, como antes.
- Los edificios se reconocen por palabras («edificio», «tipología», «departamento»…). Una obra de 3 a 6 páginas que no las diga se lee como casa.
- La pieza repetida solo se detecta si mide igual y es del mismo ambiente. Dos vistas con cotas distintas no se detectan.
- No se probó con un plano real de varias páginas ni con el modelo: solo con lecturas simuladas.
- «Releer con el modelo grande» no está disponible en planos de varias páginas.
- Lo que escribe el operador llega a la lectura de cada hoja: si describe los dos ambientes, una hoja podría traer piezas del otro.
- Las páginas extra se vuelven a rasterizar en cada mensaje: los mensajes siguientes tardan un poco más.

## Origen de las cotas

- Se guarda de qué cota sale cada medida (`origen`) y las que ninguna pieza usó (`cotas_sin_usar`). No se muestra ni avisa.
- `origen.valor` es la medida que se leyó: si difiere de la actual, el operador la corrigió. `cotas_sin_usar` es de la lectura, no se actualiza al editar.
- No se avisa por cota repetida o sin usar: en planos conocidos bien leídos saltaría casi siempre (profundidades compartidas, cotas de detalle).
- Dos medidas cruzadas entre piezas siguen sin detectarse.
- Si hay dos cotas con el mismo valor no se sabe cuál usó el modelo: quedan las dos.
- Se atribuye por coincidencia de número: una medida que vino del pedido escrito o de un lector de respaldo puede quedar anotada con una cota igual.

## Unidad de las cotas transcriptas (cm / mm)

- Sin unidad escrita, cm o mm se deduce del plano entero. Casos raros que todavía pueden dar una medida falsa: un mueble chico en mm con tres medidas distintas de 30 a 120; un año transcripto como cota en un plano en cm sin fondos; metros con la unidad escrita mezclados con enteros sueltos.
- «2,5 cm» (un espesor) se sigue leyendo como 2,5 m, igual que antes.

---

### fix/brief-stream-incompleto · MINOR · el `done` del servidor no garantiza que se haya guardado

**Detectado:** al exigir `done` en el paso 1 (diciembre 2026), leyendo `agent.py`.

**Descripción:** en varios caminos `stream_chat` manda `done` antes de guardar la conversación, y en el camino principal, si el guardado falla, igual manda `done` sin marca de error. Además no hay una marca de «procesamiento terminado» que la web pueda consultar después de un corte, así que ante un corte solo puede decir que no lo pudo confirmar.

---

### fix/pedido-ya-contestado · MINOR · casos raros al leer el pedido escrito

**Detectado:** revisión independiente, diciembre 2026.

- Lo que sigue a las medidas de la mesada («en …», «de …») se acepta sin mirar: «Anafe, mesada de 2 x 0,60 en duda» carga anafe «Sí», y «Pileta empotrada, isla de 2 x 1 en el quincho» carga «Empotrada».
- Se siguen preguntando (no cargan nada mal): «Pileta empotrada (la trae el cliente)», «c/colocación», «zócalo trasero de 5 cm y laterales».

---

### fix/lineas-borradas-vuelven · MINOR · opciones de material y líneas eliminadas

**Detectado:** revisión independiente, diciembre 2026.

- Si una opción elimina una línea por su cuenta y después la base elimina y restaura esa misma línea, la opción la vuelve a cobrar.
- Recalcular una opción desde su propio panel de Opciones pierde qué eliminadas venían de la base: restaurarla en la base puede no llegarle.
