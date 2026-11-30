# D’Angelo Marmolería — Handoff técnico para Claude Code

**Fecha de verificación documental:** 30 de noviembre de 2026.  
**Objetivo:** integrar DUX Software como fuente de catálogo y precios y destino de presupuestos generados por el sistema existente de D’Angelo.

## 1. Instrucciones de ejecución

Actuá como Senior Integration Engineer. Primero inspeccioná el repositorio existente, incluyendo CLAUDE.md, arquitectura, modelos, flujo de presupuestación, extracción de medidas desde planos, reglas comerciales, tests y manejo de secretos. No reemplaces el stack ni reescribas funcionalidades existentes. Identificá los puntos de integración mínimos y proponé un plan con archivos, contratos y pruebas. Implementá primero en modo mock/read-only; las escrituras reales requieren autorización explícita y una cuenta de pruebas o un procedimiento de prueba acordado. No inventes campos, códigos, precios ni reglas de negocio. Separá hallazgos confirmados, hipótesis y bloqueos.

## 2. Hallazgos confirmados

- DUX dispone de API REST v2 con endpoints para consultar catálogo y crear/actualizar presupuestos. El MCP oficial es exclusivamente de lectura.
- El catálogo de ítems contiene información comercial y de inventario. Los servicios de D’Angelo deben identificarse en el catálogo real; no se confirmó un endpoint separado de servicios. La API de alta de ítems documenta la clasificación `NO_STOCKEABLE`, que puede ser relevante, pero no demuestra cómo D’Angelo carga sus servicios.
- El MCP requiere un plan que incluya API y respeta los permisos del usuario conectado. Cada conexión corresponde a una empresa.
- La API v2 usa Bearer token en los ejemplos oficiales. Su límite estándar es 5 solicitudes/segundo por token, adaptable a la cuota indicada en headers. No utilizar el límite histórico de v1 para diseñar v2.
- No se hicieron llamadas autenticadas a la cuenta de D’Angelo; no se conocen todavía los permisos efectivos, identificadores, catálogo ni reglas de facturación de esta empresa.

## 3. Documentación oficial

- Índice para agentes: https://developers.duxsoftware.com.ar/llms.txt (anunciado por el portal; no se pudo recuperar desde la herramienta de navegación de esta investigación). El portal también anuncia versiones Markdown de páginas agregando `.md`; Claude Code debe intentar obtener el índice y los esquemas OpenAPI y, si no están accesibles, consultar la documentación interactiva oficial.
- Portal: https://developers.duxsoftware.com.ar/
- MCP: https://developers.duxsoftware.com.ar/docs/introduccion
- Conectar asistentes: https://developers.duxsoftware.com.ar/docs/conexion-asistentes
- Herramientas MCP: https://developers.duxsoftware.com.ar/docs/referencia-de-herramientas
- Permisos y seguridad: https://developers.duxsoftware.com.ar/docs/seguridad-privacidad
- Requisitos: https://developers.duxsoftware.com.ar/docs/requisitos
- Rate limit: https://developers.duxsoftware.com.ar/reference/rate-limit

## 4. MCP para discovery durante el desarrollo

```bash
claude mcp add --transport http dux https://mcp.duxsoftware.com.ar/mcp
```

En Claude Code ejecutar `/mcp`, elegir `dux`, Authenticate y completar el consentimiento en DUX con la empresa correcta. No ingresar credenciales en el repositorio. El MCP ofrece consultas de artículos, stock, clientes, presupuestos, ventas y listas de precios. No crea ni actualiza presupuestos. Para discovery, solicitar muestras acotadas y, cuando sea posible, anonimizadas de materiales, servicios, listas de precios y presupuestos existentes; revisar paginación. No exportar datos personales innecesarios.

## 5. API REST v2 — contratos verificados

Base URL: `https://erp.duxsoftware.com.ar/WSERP/rest/services/v2`

| Método | Path relativo | Finalidad | Referencia oficial |
|---|---|---|---|
| GET | `/empresas` | Empresa e ID | [Docs](https://developers.duxsoftware.com.ar/reference/listar_empresas-1) |
| GET | `/sucursales` | Sucursal; requiere id_empresa | [Docs](https://developers.duxsoftware.com.ar/reference/listar_sucursales-1) |
| GET | `/personales` | Personal/vendedor; filtro es_vendedor | [Docs](https://developers.duxsoftware.com.ar/reference/listar_personales-1) |
| GET | `/listas-precio-venta` | Listas e indicador de inclusión de IVA | [Docs](https://developers.duxsoftware.com.ar/reference/listar_listas_precio_venta-1) |
| GET | `/items` | Catálogo, precios y stock | [Docs](https://developers.duxsoftware.com.ar/reference/listar_items-1) |
| GET | `/items/{cod_item}` | Detalle individual | [Docs](https://developers.duxsoftware.com.ar/reference/consultar_item) |
| GET | `/stock` | Stock por depósito o producto | [Docs](https://developers.duxsoftware.com.ar/reference/listar_stock-1) |
| GET | `/clientes` | Búsqueda cliente y lista de precio asociada | [Docs](https://developers.duxsoftware.com.ar/reference/listar_clientes-1) |
| POST | `/clientes` | Alta opcional, fuera del MVP salvo aprobación | [Docs](https://developers.duxsoftware.com.ar/reference/crear_cliente-1) |
| GET | `/presupuestos` | Consulta y reconciliación | [Docs](https://developers.duxsoftware.com.ar/reference/listar_presupuestos-1) |
| POST | `/presupuestos` | Crear presupuesto | [Docs](https://developers.duxsoftware.com.ar/reference/crear_presupuesto-1) |
| PUT | `/presupuestos/{id_presupuesto}` | Reemplazar datos y líneas | [Docs](https://developers.duxsoftware.com.ar/reference/actualizar_presupuesto-1) |
| POST | `/pedidos` | Evolución futura, no MVP | [Docs](https://developers.duxsoftware.com.ar/reference/crear_pedido-1) |

`GET /items`: filtros útiles `cod_item` (exacto), `id_lista_precio`, `id_deposito`, `id_rubro`, `id_sub_rubro`, `fecha_ult_actualizacion`, `habilitado`, `offset`, `limit` (máximo 50). Este listado no se filtra por empresa. No asumir que `tipo_item` distingue servicios: clasifica composición, no clasificación comercial. Verificar ámbito de catálogo para cuentas multiempresa.

`GET /stock`: enviar exactamente uno entre `id_deposito` y `cod_item`. El endpoint documenta restricciones para variantes; verificar si la marmolería las utiliza. No confundir stock numérico con disponibilidad de placas enteras o retazos aprovechables.

`GET /clientes`: permite filtrar por `id_empresa`, `id_cliente`, `apellido_nombre`, `nro_doc`, `email`, `id_lista_precio_venta` y otros. No elegir automáticamente un cliente ambiguo.

`GET /presupuestos`: requiere `fecha_desde` y `fecha_hasta` en formato `YYYY-MM-DD`; admite filtros por cliente, sucursal y número. Permite recuperar líneas y montos.

## 6. Creación de presupuestos — contrato parcial confirmado

`POST /presupuestos` devuelve HTTP 201 en éxito. Campos superiores documentados:

- `id_sucursal`, `id_personal`, `id_cliente`: obligatorios.
- `id_empresa`: requerido si el token accede a más de una empresa; usar el ID verificado de D’Angelo de forma explícita.
- `items`: array obligatorio no vacío.
- Otros campos disponibles: `tipo_documento`, `dni_cuit`, `id_moneda`, `cotizacion_dolar`, `condicion_pago`, `observaciones` (hasta 4000 caracteres), `lugar_entrega`, `transporte`, `plazo_entrega`.
- La respuesta documenta `detalles[]` con las líneas creadas.
- `PUT /presupuestos/{id_presupuesto}` reemplaza los datos y los ítems; no es un PATCH. No permitir ediciones ciegas ni sobre presupuestos facturados.

**Bloqueo deliberado:** la vista HTML accesible no desplegó el esquema interno de `items[]`. Antes de implementar escrituras, recuperar el esquema OpenAPI/Markdown o inspeccionar el formulario interactivo y validar nombres, tipos, obligatoriedad, unidad, cantidad, precio, impuestos, descuentos y respuesta de IDs. No reutilizar el contrato de compras/pedidos por analogía. No enviar un JSON inventado a producción. Confirmar asimismo cómo DUX calcula totales y si permite cantidad decimal y precio unitario explícito para los SKU reales.

## 7. Discovery y mapeo de negocio

Consultar empresas, sucursales, personal, listas, catálogo paginado y una muestra de presupuestos históricos. Elegir IDs con un responsable. Documentar el mapeo de los campos reales de DUX al dominio:

- SKU/código, descripción, familia/rubro, material, color, espesor, terminación.
- Unidad comercial: m², metro lineal, unidad, placa, trabajo u otra.
- Precio de venta, lista, moneda, IVA incluido o excluido, costo si está autorizado, estado, vigencia o fecha de lectura.
- Servicios potenciales: corte, canto, pulido, perforación, colocación, traslado, retiro. Son candidatos, no un catálogo confirmado.
- Verificar cómo se cotizan merma, placa completa, mínimo facturable, retazos, desperdicios, descuentos y margen; no imponer fórmulas no aprobadas.
- Comparar presupuestos históricos con el cálculo actual para detectar redondeos, IVA y cargos. Asegurar que no se aplique margen dos veces cuando DUX ya entrega precio final de venta.

## 8. Arquitectura propuesta (adaptar al repositorio)

```mermaid
flowchart TD
    A[Plano o medidas] --> B[Extracción IA estructurada]
    B --> C[Validación geométrica y humana]
    D[DUX API catálogo y precios] --> E[Motor determinístico]
    C --> E
    E --> F[Borrador versionado]
    F --> G[Aprobación humana]
    G --> H[Revalidación de precios y permisos]
    H --> I[DUX API POST presupuesto]
    I --> J[Reconciliación y registro de ID]
    J --> K[PDF o presentación existente]
```

DUX es fuente de verdad de los datos comerciales acordados; el sistema D’Angelo conserva documentos, geometría, reglas propias, trazabilidad y snapshot de precios del presupuesto. No mantener un segundo catálogo editable independiente sin necesidad. El MCP es opcional para discovery, no una dependencia del runtime. Si ya hay un agente/orquestador, integrar herramientas tipadas sin migrar a otro SDK por defecto. La IA puede proponer coincidencias y extraer medidas, pero no establecer precios, impuestos ni aprobar escrituras.

Contratos internos sugeridos (nombres ilustrativos, no campos de DUX):

- `DuxClient`: HTTP, autenticación, paginación, límites, errores, telemetría.
- `DuxCatalogAdapter`: búsqueda, detalle, precios, stock y normalización.
- `QuoteCalculator`: geometría, conversiones de unidad, merma, cantidades, reglas, impuestos y redondeo decimal exacto.
- `DuxQuoteAdapter`: mapeo del borrador aprobado al contrato real, creación, lectura y reconciliación; actualización posterior opcional.
- `QuoteRepository`: versión, snapshot, hash, estado, usuario aprobador, IDs DUX, tiempos y errores redactados.

Tools internas posibles: `search_catalog`, `get_item_price`, `get_stock`, `resolve_customer`, `calculate_quote`, `validate_quote`, `submit_approved_quote`. No exponer una tool de escritura libre al LLM: ejecutar únicamente mediante servicio backend con comprobación de rol, versión y aprobación.

## 9. Configuración y resiliencia

Variables propuestas; adaptar a la convención existente:

```dotenv
DUX_BASE_URL=https://erp.duxsoftware.com.ar/WSERP/rest/services/v2
DUX_API_TOKEN=
DUX_COMPANY_ID=
DUX_BRANCH_ID=
DUX_PERSONNEL_ID=
DUX_DEFAULT_PRICE_LIST_ID=
DUX_MODE=mock
DUX_WRITE_ENABLED=false
```

Token exclusivamente backend/gestor de secretos; nunca en frontend, prompts, logs o Git. Solicitar token de mínimo privilegio y confirmar plan y permisos de lectura/escritura con el administrador. No asumir que OAuth del MCP sirve como token REST.

Prueba de conectividad de solo lectura (con token ya exportado por el responsable):

```bash
curl --fail-with-body -sS \
  "$DUX_BASE_URL/empresas" \
  -H "Authorization: Bearer $DUX_API_TOKEN" \
  -H 'Accept: application/json'
```

- Leer `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` y respetar `Retry-After` ante 429. Implementar coordinación por token entre workers; utilizar backoff con jitter y timeouts.
- Procesar `datos`, `paginacion` (incluyendo `hay_mas`) e `id_solicitud` cuando presentes; no asumir que todos los endpoints tienen idéntico envelope.
- 400: validación, no reintentar automáticamente. 401/403: credenciales/permisos, detener. 429: esperar cuota. 5xx: reintentos acotados de lectura. Para escritura, timeout o 503 implican resultado incierto; reconciliar antes de repetir.
- Cache de catálogo con TTL configurable, separar por ámbito/empresa/token cuando corresponda y lista; revalidar precios al aprobar o registrar. Si cambia el total, invalidar aprobación y pedir revisión. Usar fecha de lectura; no atribuir vigencia que DUX no informó.
- No asumir soporte de idempotency keys del proveedor. Usar clave única local por versión aprobada, lock, outbox/estado persistente y reconciliación con una referencia interna en observaciones si D’Angelo lo autoriza. Si resultado incierto, bloquear nuevo POST hasta reconciliar o intervención humana. No garantizar exactly-once externo sin soporte del proveedor.
- Registrar IDs reales devueltos por DUX, comparar importes y líneas con snapshot y marcar diferencias; no emitir documento al cliente como definitivo si hay discrepancias.

## 10. Motor de presupuesto y ejemplo ilustrativo

Para una pieza rectangular de 2,40 m × 0,60 m: superficie neta = 1,44 m². Con merma hipotética del 10%, cantidad teórica = 1,584 m², únicamente si el material se vende por m² y esta regla está autorizada. Para placas completas, optimización de corte y disposición de piezas, aplicar otra estrategia validada. El canto lineal se mide sobre lados trabajados, no necesariamente sobre todo el perímetro. Huecos pueden generar cargos sin reducir material comprado; confirmar la regla.

El precio unitario proviene de DUX para el SKU y lista elegidos. Los servicios se mapean a sus propios SKU/unidades. Usar Decimal o la solución monetaria existente; no operar dinero con floats binarios. No cotizar si faltan unidad, SKU, moneda, precio o medición necesaria. Mostrar hipótesis al revisor, no al cliente como certezas.

## 11. Fases de implementación

1. **PLAN / Discovery:** inspección del repositorio, lectura de docs, inventario de endpoints y esquema OpenAPI, revisión de configuración y reglas con el cliente. Entregar lista de archivos, mapeo y bloqueos.
2. **Lectura:** cliente REST, fixtures anonimizadas, autenticación, paginación, limitación de tasa, catálogo, precios, clientes, stock. Mock y read-only por defecto. Prueba con credenciales autorizadas sin escrituras.
3. **Presupuestación local:** conectar catálogo al motor actual, normalizar unidades y monedas, snapshot y aprobación por versión. Comparar contra casos reales históricos.
4. **Escritura:** implementar POST solo después de confirmar `items[]`, permisos y entorno. Crear un presupuesto de prueba autorizado, recuperarlo por GET, verificar IDs, líneas e importes. No ejecutar POST en cuenta real sin consentimiento.
5. **Operación:** reconciliación, control de concurrencia, auditoría, alertas, documentación y rollout mediante feature flag. PUT y envío automático al cliente quedan para aprobación posterior.

## 12. Pruebas y criterios de aceptación

- Unit tests de conversiones (mm/cm/m), áreas, unidades lineales, cantidades fraccionarias, IVA incluido/excluido, redondeo, moneda y ausencia de precios.
- Tests de mapeo con respuestas reales anonimizadas, múltiples listas, servicios no stockeables, SKU deshabilitado, coincidencia ambigua y lista incorrecta.
- Tests de integración mock: paginación completa, 429 y Retry-After, 401/403, timeout, 503, cambio de esquema y cuotas.
- Tests de aprobación: usuario sin permisos, versión modificada, precio desactualizado, doble click, concurrencia, fallo tras escritura, conciliación de IDs y totales, no repetir POST incierto.
- E2E: plano → borrador → validación → aprobación → presupuesto DUX → lectura → PDF existente; sin inventar precios ni efectuar escritura no autorizada.
- Aceptación: coincidencia de importes y líneas con casos aprobados, catálogo actualizado según política de frescura, un presupuesto confirmado por versión, auditoría y desactivación de escrituras. Sin datos de producción en fixtures.

## 13. Pendientes para D’Angelo y DUX

- ¿Qué plan y permisos de API tiene la cuenta? ¿Hay sandbox o empresa de prueba?
- ¿Qué empresa, sucursal, personal y lista de precios corresponden?
- ¿Cómo están cargados servicios, placas, materiales, espesores, unidades y moneda? ¿Se pueden obtener todos los precios comerciales requeridos?
- ¿Qué reglas de desperdicio, mínimo, corte, colocación, descuento e impuestos usa D’Angelo?
- ¿Cuál es el esquema exacto de `items[]`, respuesta del POST, ID y número de presupuesto? ¿Cómo representa precios con/sin IVA, decimales y moneda? ¿Hay campo de referencia externa o soporte de idempotencia?
- ¿DUX permite recuperar el PDF oficial de un presupuesto? No está verificado: conservar el generador existente si no se confirma.
- ¿Quién aprueba el presupuesto y quién puede registrarlo? ¿Qué ocurre si se modifica luego en DUX?

## 14. Entregable esperado de Claude Code

Antes de escribir código, devolver un diagnóstico del repo, contratos oficiales verificados, diseño de integración concreto, mapeo inicial y plan. Luego ejecutar las fases autorizadas, registrar pruebas reales vs mocks y mantener el proyecto funcional. No reportar integración productiva exitosa sin llamada autenticada y conciliación. No modificar datos externos sin aprobación. El alcance de este handoff es DUX; no introduce una reescritura de extracción de planos, frontend ni lógica comercial existente.
