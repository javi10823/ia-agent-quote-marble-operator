# Reglas de negocio — decisiones y dónde viven

Las reglas fuente (prompt del LLM, con tope de tokens: test_token_budget) están en `api/rules/*.md` (las lee el LLM) y los valores editables en `api/catalog/config.json`
(panel `/configuracion`). Este archivo guarda las **decisiones** y cómo las aplica el código.

## Descuento de edificio (18 %) — decidido por Javi el 27/11/2026
- Aplica cuando la **suma de m² de todos los materiales de la obra** es **> 15** (estricto: con 15,00 no aplica).
- Config: `discount.building_min_m2_threshold` (15) y `discount.building_percentage` (18) — panel → Descuentos.
- Código: `calculate_quote` recibe `edificio_otros_m2` (m² de los otros materiales ya cotizados de la obra, que arma el
  handler desde el breakdown y `_prior_calcs`) y devuelve `edificio_total_m2`.
- Un material cotizado antes de que la obra pasara el umbral queda sin el 18 %: el Paso 2 avisa "recalculá X". No se
  recalcula solo.
- Un descuento manual del operador gana sobre el automático. Edificio exige que el operador lo haya dicho
  (`edificio_authority.py`).

## Corte a 45° con faldón — decidido por Javi el 02/12/2026
- Todo faldón cobra su corte a 45°, y los metros son **el doble** de los del faldón.
- Evidencia: presupuesto real N° 6751 (faldón 3,79 ml → CORTE45 7,58 ml).
- Config: `frentin.corte45_siempre` (default `true`; en `false` solo se cobra si el pedido dice inglete / 45°).
- Código: `calculate_quote` (`_corte45_siempre_con_faldon`, ítem "Corte 45" = ml × 2). SKU `CORTE45DEKTON/NEOLITH` en sinterizados.
- Tests: `api/tests/test_list_pieces.py` (corte 45 con faldón y con la regla apagada).

## "Sin pileta" — regla configurable (27/11/2026)
- Config: `defaults.sin_pileta_cobra_agujero` (panel → Defaults operativos). Default `true`.
- `true` (histórico): "sin pileta" / "sacar pileta" / "quitar pileta" a secas = el cliente la trae → no se cobra el
  producto pero SÍ el agujero y pegado (PEGADOPILETA).
- `false`: esas frases = no hay pileta → no se cobra nada de pileta.
- Las frases que nombran el producto ("sin producto de pileta", "cliente trae la pileta", "D'Angelo no provee")
  siempre significan "el cliente la trae" (se cobra el agujero), con la regla en `true` o `false`.

## Descuentos comerciales
- Los decide el operador: un `discount_pct` / `mo_discount_pct` que pasa el LLM solo vale si ese % figura en lo que
  escribió el operador (o ya estaba en el cálculo guardado), entre 1 y 50 (`discount_authority.py`). "Sacá el
  descuento" lo anula. Los automáticos (arquitecta, edificio, cantidad) no cambian.

## Correcciones a mano del cálculo (paso 4) — decidido el 03/12/2026

El código o la IA pueden equivocarse, así que en el paso 4 el operador puede **eliminar** una línea (material, sobrante, mano de obra, flete, pileta), **cambiar su precio unitario** o **su cantidad**.

- **Quién calcula:** el código. Subtotales, descuento de material, descuento de MO (sin flete), total ARS y total USD se recalculan con la misma fórmula que `calculate_quote` (`compute_mo_totals`) a partir de las líneas ya editadas. El modelo nunca interviene.
- **Origen humano:** cada línea editada queda marcada "editada" con el valor calculado original a la vista; se puede deshacer (una línea o todas) y vuelve al valor calculado. Una línea cambiada a mano no tiene "base s/IVA" (se muestra "—" en vez de inventarla).
- **Motivo + auditoría:** cada corrección pide el motivo con un clic (omitible; se guarda en `correction_feedback` con acciones `calc_edit` / `calc_delete`) y deja evento de auditoría (`calc.line_edited`, `calc.line_restored`).
- **PDF y Excel** salen con las líneas editadas (leen el mismo breakdown). Editar un presupuesto "Generado" lo vuelve a Borrador (hay que regenerar el PDF).
- **Presupuesto ENVIADO: no se edita (409 `presupuesto_enviado`).** El cliente ya recibió un PDF y el Drive quedaría distinto del cálculo sin que nadie lo note. Para corregirlo, el operador lo vuelve a "Generado" (transición `sent → validated`, ya existente), edita (pasa a Borrador) y regenera el PDF. El editor del paso 4 muestra el mensaje en español. Se eligió bloquear y no "permitir y marcar PDF desactualizado" porque `_compute_pdf_outdated` no ve estos cambios de forma confiable y el estado "Enviado" dejaría de ser verdad.
- **Regla ante un recálculo — las correcciones SE PIERDEN.** Si después se cambia el despiece, se cambian las opciones del presupuesto (pileta, anafe, tomas…) o el cálculo se rehace por cualquier otro camino (chat, `calculate_quote`, `patch_quote_mo`), las ediciones manuales se descartan: el cálculo nuevo manda. Se detecta por una firma de los valores; si no coincide, las ediciones quedan obsoletas. El paso 4 lo avisa en naranja ("Se perdieron tus correcciones a mano"), el editor ya advierte antes de que pase, y queda el evento `calc.edits_discarded`. Se eligió descartar y no conservar porque no hay forma segura de "reaplicar" un precio o una cantidad a líneas que pueden haber cambiado de cantidad o desaparecido.
- **Fuera de alcance hoy:** presupuestos de edificio (la vista de cálculo todavía no los muestra) y agregar líneas nuevas.

## Preguntas abiertas
Ver `docs/known-issues.md` (secciones DEUDA-PREGUNTA): refuerzo MDF, plazo de entrega.
