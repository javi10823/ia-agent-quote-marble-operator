---
name: marble-qa
description: Corre la batería de QA completa del operador de presupuestos D'Angelo (brief → contexto → despiece → cálculo → PDF) con checklists precargados, el brief complejo de referencia y los resultados esperados. Usar en CADA iteración: antes de dar por terminado cualquier cambio en el flujo de presupuestos, después de cada deploy, y cuando Javi diga «probemos», «hacé una pasada», «corré los checklists» o «validá paso a paso». Termina con una revisión final independiente de Opus.
---

# marble-qa · QA completo del operador D'Angelo

Objetivo de Javi (30/11/2026): **un brief de texto complejo (muchos servicios, varios materiales) tiene que salir perfecto de la A a la Z, sin errores críticos de UI, UX ni funcionamiento.** Recién después se trabaja con planos en PDF (más difícil).

## Qué hay acá
- `references/golden-brief-complejo.md` · el brief de prueba y qué tiene que salir en cada paso.
- `references/checklists/` · un checklist por tema. El de **despiece es el principal** (`02-despiece.md`).
- `references/opus-review-brief.md` · el pedido para la revisión final de Opus.
- `scripts/probe.js` · comprobación de pantalla (scroll, textos rotos, cortes) para pegar en el navegador.
- `scripts/run_text_flow.js` · corre el flujo por la API y vuelca un informe en JSON.
- `scripts/golden_expected.py` · calcula con el calculador del repo lo esperado para el brief de referencia.

## Severidad
- **CRÍTICO**: plata mal o faltante · dato del cliente u obra incorrecto o perdido · un paso que no se puede continuar · un PDF inutilizable · algo borrado sin pedirlo.
- **MAYOR**: confunde o hace perder tiempo, pero no rompe ni cambia la plata.
- **MENOR**: estético o de texto.
**Criterio de salida: cero críticos y todos los ítems ✅ o con una excepción que Javi aprobó por escrito.**

## Procedimiento de cada iteración
1. **Preflight.** `main` en verde, sin PRs abiertos, últimos deploys publicados (Railway ~3 min, Vercel ~2 min después del merge; verificar en vivo, no por tiempo). Anotar el commit.
2. **Estado limpio.** 0 presupuestos propios de prueba. Borrar solo lo creado en pruebas, y con `DELETE /api/quotes/{id}?keep_drive=true` si no se quiere tocar Drive. **Nunca borrar presupuestos que no se crearon en la prueba sin OK explícito de Javi** (el borrado cascada a la familia y, sin `keep_drive`, borra el archivo de Drive).
3. **Probar COMO UN OPERADOR, con la pantalla** (regla de Javi, 30/11): clic, tipeo, editar cada campo, abrir el chat de cada pieza y preguntar, recargar. La API/JSON solo sirve para medir números; **un ítem no se tilda ✅ por haberlo visto por API**. Si la sesión del navegador venció, pedirle a Javi que inicie sesión (no se tipean contraseñas).
3b. **Correr el flujo de referencia** (`golden-brief-complejo.md`) desde la interfaz, como un operador: Nuevo presupuesto → brief → Contexto → Despiece → Cálculo → PDF. En cada pantalla: capturar, correr `scripts/probe.js`, y recorrer el checklist del tema.
4. **Comparar con lo esperado**: `scripts/golden_expected.py` + los datos del flujo (`scripts/run_text_flow.js`). Cualquier diferencia de piezas, material, servicios o totales es crítica hasta demostrar lo contrario.
5. **Informe.** Copiar `references/report-template.md` a `docs/qa-runs/AAAA-MM-DD-run-N.md` y completarlo: cada ítem ✅/❌/N-A con la evidencia (valor medido, no «se ve bien»).
6. **Si hay críticos:** corregir (PR chico por causa, con test que falla sin el arreglo), mergear, esperar el deploy y **volver al paso 2**. No se avanza con un crítico abierto.
7. **Cuando todo esté ✅ (aprobación de Sonnet): revisión final de Opus** (ver abajo). Si Opus encuentra algo crítico, se vuelve al paso 2.
8. **Cierre:** informe final a Javi con lo medido, lo que no se pudo verificar, y el run archivado.

## Revisión final de Opus (obligatoria)
Solo cuando la sesión de Sonnet dio todo por aprobado. Lanzar un `Agent` con `model: "opus"`, en primer plano y hasta el final, con `references/opus-review-brief.md`. Se le pasan **rutas** (informe del run, golden, checklists, código relevante), **nunca las conclusiones** del run. Opus debe verificar por su cuenta (leer código, consultar la API en solo lectura, mirar las capturas) y devolver hallazgos con severidad. El skill no está cumplido hasta que Opus devuelva **cero críticos**. Desacuerdos entre Sonnet y Opus se resuelven mirando el dato, no el argumento.

## Reglas de higiene
- Datos de prueba ficticios (clientes «Estudio Prueba …»); jamás datos reales de clientes.
- Nada sale al exterior: no enviar mails ni mensajes a clientes. Generar el PDF sí crea archivos en Drive (es el comportamiento normal); se borran desde el sistema cuando Javi lo indique.
- Cada error nuevo que aparezca se agrega al checklist que corresponda **antes de cerrar la iteración** (el skill tiene que aprender), con cómo se verifica.
- Si un arreglo toca precios o reglas de negocio, decirlo de frente y dejarlo reversible (opción de configuración) o pedir OK a Javi.
