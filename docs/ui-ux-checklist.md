# Revisión de UI/UX · checklist (30/11/2026)

Pedido de Javi: «no se puede usar el sistema así, hacé un checklist y arreglá los problemas».
Se recorrió cada pantalla de escritorio (1440×900) en la app real de producción, con capturas y
comprobaciones automáticas (qué contenedor scrollea, qué se corta, textos rotos como `—d` o
`undefined`). Estado: ✅ arreglado en un PR · ⏳ pendiente · 🔎 a decidir con Javi.

## Bloquean el uso

| # | Pantalla | Problema | Estado |
|---|---|---|---|
| 1 | Home | La lista no scrollea: de 111 presupuestos solo se alcanzan los primeros (el `.page` de escritorio no scrollea y la home no tenía contenedor propio). | ✅ PR 581 |
| 2 | Home | El clic abre el presupuesto solo si se hace sobre el nombre del cliente; en material, monto o estado no pasa nada. | ✅ PR 581 |
| 3 | Home | Los estados reales (`pending`, `validated`) se mostraban como «Borrador»: 96 de 111 figuraban así. | ✅ PR 581 |
| 4 | Despiece | El menú «⋯» de cada pieza se cortaba en las últimas filas (la tabla tiene `overflow-y: hidden`) y decía «sobre t2» en vez del nombre. | ✅ PR 580 |
| 5 | PDF | «No pude cargar el PDF preview» sin ningún botón. Falla cuando la sesión (unos 60 min) venció o no llega al servidor. | ✅ lote 2 (botones) + lote 3 (mensaje claro). 🔎 Que el PDF no dependa de la sesión del servidor queda como mejora. |
| 6 | Presupuesto (todas las pantallas) | El título era «Presupuesto 9aa1da65» y el breadcrumb el UUID entero con «—»: el servidor no recibe la sesión y caía al marcador. | ✅ PR 581 (se completa en el navegador) |

## Datos falsos o engañosos

| # | Pantalla | Problema | Estado |
|---|---|---|---|
| 7 | Home | Contadores de los chips (Borrador 6, Enviado 12…) y «Tenés 47 presupuestos» eran un dataset de ejemplo; hay 111. | ✅ PR 581 |
| 8 | Menú lateral | «18» en Presupuestos y «42» en Clientes escritos a mano en el código. | ✅ PR 581 |
| 9 | Home | «hace —d» en Última actividad y «— m²» partido en dos líneas. La API sí trae la fecha de actualización. | ✅ PR 581 (actividad real; m² queda en guion porque el listado no lo trae) |
| 10 | Encabezado | Chip «DRAFT» (en inglés) aunque el presupuesto esté validado. | ✅ PR 581 |
| 11 | Contexto | Presupuestos ya armados mostraban Cliente y Localidad como «FALTA» aunque el presupuesto los tiene. | ✅ lote 2 |

## Textos

| # | Pantalla | Problema | Estado |
|---|---|---|---|
| 12 | Contexto | El banner repetía la frase: «Valentina extrajo del brief: extraje los datos del brief… Revisalo y editá lo que haga falta.» (la frase genérica venía del propio backend) | ✅ lote 3 |
| 13 | Varias | «Marina» (no existe) en el banner del Contexto («Marina editó N campos»), en Configuración y como **firma del mail al cliente**. | ✅ lote 2 |
| 14 | Clientes | Mostraba texto de desarrollador («Backend sin endpoints… sub-PR posterior»). | ✅ lote 2 |

## Visual

| # | Pantalla | Problema | Estado |
|---|---|---|---|
| 15 | Configuración | Los inputs eran blancos sobre el tema oscuro. | ✅ lote 2 |
| 16 | Home | La fila de Gmail y «Tenés N presupuestos» quedaban en la misma fila que el saludo (el estilo viejo del encabezado era una fila). | ✅ lote 3 |
| 17 | Despiece | La columna «#» muestra ids internos (`t1`, `t2-z1`): ahora `1`, `2.z1`, `3.f1`. | ✅ lote 3 |
| 18 | Home | Quedan presupuestos de prueba (ej. «Marina Rodriguez Nielsen») mezclados con los reales. | 🔎 borrar con OK de Javi |

## Todavía sin recorrer
Mobile (la home tiene versión de lista para celular), la pantalla Brief de un presupuesto ya creado,
Auditoría, login, y el flujo completo de «Crear presupuesto desde Gmail» en la interfaz.
