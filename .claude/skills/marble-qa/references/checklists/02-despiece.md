# Checklist · DESPIECE (el principal)
Verificar en la pantalla Despiece **y** en `GET /api/quotes/{id}/pieces` + `quote_breakdown.dual_read_result`. Cada ítem: ✅ / ❌ + valor medido.

## Piezas (cada presupuesto, uno por material)
- [ ] **D1 (CRÍTICO)** Todas las piezas del brief para ese material están, con las medidas exactas (largo × ancho) y cantidad.
- [ ] **D2 (CRÍTICO)** Ninguna pieza de otro material; ninguna pieza repetida o inventada.
- [ ] **D3 (CRÍTICO)** La pieza lleva su tipo correcto: mesada/isla = encimera · zócalo · **alzada** · **faldón** (frentín). Regrueso NO es pieza (es un servicio por ml).
- [ ] **D4** Zócalos: ml y alto correctos; quedan asociados a su tramo; heredan la cantidad del tramo.
- [ ] **D5** Faldón: ml × alto exactos, cantidad correcta; aparece como pieza `faldón` (no como zócalo).
- [ ] **D6** Cantidades × m²: `m² = round_half_up(largo×ancho, 2) × cantidad`; el total de la tabla = suma de las filas.
- [ ] **D7** Nombre de cada pieza legible (no ids internos como `t2-z1`); columna `#` ordenada y comprensible.
- [ ] **D8** Piezas con medida dudosa llevan el chip VERIFICAR y el motivo; las confirmadas por el texto no.

## Coherencia con el resto
- [ ] **D9 (CRÍTICO)** Material del despiece = material del presupuesto = material del cálculo.
- [ ] **D10 (CRÍTICO)** Si el brief pide otros materiales, el sistema los separa en presupuestos propios (ver `06-multi-material.md`) y no los pierde: la suma de piezas de los N presupuestos = piezas del brief.
- [ ] **D11** m² del encabezado = m² de la tabla = m² del cálculo (mismo formato, coma decimal).
- [ ] **D12** Los textos del banner no mienten: sin «leyendo el plano» cuando no hay plano; «en N pasadas» solo si corresponde.
- [ ] **D13** Avisos (`warnings`) claros, en español, sin jerga, y solo los que corresponden.

## Edición y acciones
- [ ] **D14 (CRÍTICO)** Editar largo/ancho/cantidad de una pieza recalcula la fila y el total, marca EDITADO y se guarda (recargar y sigue).
- [ ] **D15 (CRÍTICO)** Agregar una pieza a mano y eliminar una pieza funcionan; el menú «⋯» se ve entero (no se corta), muestra el nombre de la pieza y «Eliminar» pide confirmación.
- [ ] **D16** «Re-generar despiece» no pierde las ediciones del operador sin avisar.
- [ ] **D17** Deshacer/descartar una edición vuelve al valor original.
- [ ] **D18 (CRÍTICO)** «Confirmar y seguir» lleva al Cálculo **con lo confirmado**: piezas y material del cálculo = piezas y material del despiece (cantidad por cantidad).
- [ ] **D19** El chat «Ayuda con esta sección» abre, responde sobre ESTA pieza y no cambia datos sin decirlo.

## Interfaz
- [ ] **D20** La tabla scrollea y los botones inferiores («Confirmar y seguir») quedan visibles/alcanzables.
- [ ] **D21** Hit targets ≥ 24 px en acciones; el foco con teclado se ve; Enter/Tab/Esc editan como dice el texto.
- [ ] **D22** Estados de carga y de error con salida (reintentar / volver), nunca una pantalla muerta.

## Agregado 30/11 (Javi vio estos fallos en pantalla; yo los había tildado probando solo por API)
- [ ] **D23 (CRÍTICO)** **Chat de una pieza**: abrir «Preguntar a Valentina sobre <pieza>» y escribir «¿de dónde sale eso?», «¿qué bacha asumiste?», «¿por qué esa medida?». La respuesta es de ESA pieza (medida, origen, línea del pedido), en 2-6 líneas, sin tablas, sin «modo patch / documentos / Paso 2» ni estado interno, y no cambia datos. Verificar en pantalla, no solo por API.
- [ ] **D24 (CRÍTICO)** **Todo es editable**: probar con el teclado/mouse, una por una, cada celda de cada pieza (largo, ancho, cantidad, tipo, nombre), agregar pieza, borrar pieza, y cada opción (pileta, anafe, tomas, regrueso). Anotar cuáles NO se pueden editar. Recargar: lo editado sigue.
