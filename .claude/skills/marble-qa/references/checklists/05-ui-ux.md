# Checklist · UI / UX (todas las pantallas, escritorio 1440×900)
Correr `scripts/probe.js` en cada pantalla y registrar lo que devuelve.
- [ ] **U1 (CRÍTICO)** Toda pantalla se puede **scrollear hasta el final** y sus botones de acción quedan alcanzables (probe: contenedor que scrollea; sin contenido cortado con `overflow: hidden`).
- [ ] **U2 (CRÍTICO)** Ningún elemento se pisa con otro ni queda cortado (menús, botones, textos); probar con ventana 1280×720.
- [ ] **U3 (CRÍTICO)** Toda fila/tarjeta que parece clickeable abre su destino con clic en cualquier parte.
- [ ] **U4 (CRÍTICO)** Cero datos falsos: contadores, estados, m², fechas salen de datos reales (nada de ejemplo, nada de «—d», «NaN», «undefined», «[object»).
- [ ] **U5** Estados con nombre en español (Borrador / Pendiente / Validado / Enviado); chip coincide en lista y encabezado.
- [ ] **U6** Encabezado de presupuesto: título = cliente y obra; breadcrumb con id corto; sin UUID entero.
- [ ] **U7** Cada error tiene una salida (reintentar / volver); sin pantallas muertas.
- [ ] **U8** Textos sin repeticiones, sin jerga de desarrollo, sin «Marina» (el operador es Javi); voseo.
- [ ] **U9** Formato numérico es-AR consistente (coma decimal, miles con punto, m² con coma).
- [ ] **U10** Carga: skeleton/mensajes con tiempo estimado; no quedan «cargando» eternos.
- [ ] **U11** Home: lista completa scrollea; chips con contadores reales; búsqueda; «Revisar casilla» (Gmail); encabezado apilado.
- [ ] **U12** Configuración, Catálogo, Clientes: sin textos de desarrollo; inputs con el tema oscuro; guardar/descartar funcionan.
- [ ] **U13** Teclado: Tab/Enter/Esc en edición inline; foco visible; botones con nombre accesible.
- [ ] **U14** Sesión: sin cerrarse sola en medio de un flujo; si vence, mensaje claro y vuelta al mismo lugar.
- [ ] **U15** Celular (lista de la home y pasos): se puede usar o dice claramente que no.
