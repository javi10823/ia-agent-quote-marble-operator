# Banco de regresión de lectura de planos

Planos reales con el resultado que cobró el taller (`esperado.json`). Sirve para medir un cambio
**antes** de mergearlo: ningún caso debería empeorar. Se corre con `api/scripts/bench_planos.py`.

| Caso | Qué es | Tipo |
|---|---|---|
| `c01-cocina-l-isla-lavadero` | L sin cota en un brazo + lavadero + isla, 3 opciones de material | foto sin texto |
| `c02-cocina-u-cad` | cocina en U, CAD exportado a imagen | imagen sin texto |
| `c03-vivienda-cuatro-sectores` | cocina, baños, lavadero y galería; alzadas y faldón | imagen sin texto |
| `c04-cocina-a-mano` | dos mesadas dibujadas a mano, foto girada | foto sin texto |
| `c05-mesada-chica-mensulas` | mesada chica, sin pileta ni anafe | PDF con texto |
| `c09-cocina-l-mm` | L acotada en milímetros (4300, 1500, 620), «ZOCALOS 6 CMS ALTO» escrito en 3 lados (uno en vertical) | PDF con texto |
| `c10-cocina-3-tramos` | Tres tramos sueltos, «sin zócalo», cotas con texto rotado, 2 piletas | PDF con texto |
| `c11-cocina-banos-toilette` | Cocina de 5,00 m que toca el borde superior de la hoja, 3 baños iguales, toilette con faldón; 3 materiales y 2 alturas de zócalo | PDF con texto |
| `c12-cocina-l-isla-patas` | Hoja enorme (2384x1684 pt: a 300 dpi pasa los 8000 px de la API), anchos sin cero (".60"), L con isla y patas laterales | PDF con texto |
| `c13-cocina-bano-toilette-frentin` | Cocina con escalón (2,73 + 0,39), baño principal y toilette con frentín; cotas con texto rotado e invertido; sin zócalo | PDF con texto |
| `c06-bano-h`, `c07-bano-m`, `c08-bano-c` | desarrollos de baño con detalle de bacha | PDF con texto |

## Cómo se agrega un caso nuevo (de a uno)
1. Plano + presupuesto final del taller → `esperado.json` (`m2_mesadas`, `zocalo_ml`, `tramos_en_blanco`, opcional `faldones`).
2. Plano sin texto: `plano.jpg` + `etapa1.json` (sale del `dual_read_result`). Con texto: `plano.pdf` + `caso.json`.
3. Correr el banco, arreglar, y volver a correrlo entero antes de mergear.

## Anonimización (obligatoria antes de commitear)
- Nada de nombres de cliente, obra, empresa ni dirección en el nombre de la carpeta, los JSON ni el plano.
- En el plano se tapan logos, carátula, comitente, ubicación, teléfono, mail y web. Se verificó que las
  cotas y las leyendas que lee el extractor de texto quedan idénticas al original.
- Sin metadatos (EXIF, autor, producto) en los archivos.
- Los briefs no llevan nombres ni localidades distintas de la ciudad del taller.

## Servicios (cálculo)

El banco también compara **qué servicios cobra** el sistema, no cuánto: pegado de pileta, colocación, flete, anafe, etc., por tipo y cantidad. Los precios del taller están actualizados y los del sistema no, así que el monto no es vara.

1. Corré el plano de punta a punta en producción (despiece → cálculo).
2. Bajá `GET /api/quotes/{id}` a un .json.
3. `cd api && python scripts/comparar_servicios.py c10 presupuesto.json`

Cada `esperado.json` con servicios trae `"servicios": [{"servicio": "pegado pileta", "cantidad": 2}, ...]` y, si el taller no cobró algo que el sistema suele agregar, `"servicios_no_cobrados": ["anafe"]`.

## Puntaje (0 a 100 %)

`python scripts/bench_planos.py --n 5 --puntuar` (desde `api/`) imprime y guarda en `resultados/<fecha>.md`
el puntaje por caso y el global. Lógica en `api/scripts/puntuar_planos.py` (nunca puntúa precios).

- **Lectura:** m² 30 · piezas 25 · zócalo 15 · faldón 15 · tramos en blanco 15. Inventar una medida donde el taller dejó en blanco vale 0.
- **Sin vara = sin medición:** una dimensión sin dato, o marcada `"vara": {"zocalo": "dudosa"}` en `esperado.json`, se saca del caso y el resto se repondera. La columna "cobertura" dice cuántas de las 5 se midieron. El número es provisorio hasta que se carguen `piezas[]` y servicios.
- **Global:** media de los casos (cada plano pesa igual) y piso (media de los mínimos).
- **Campos nuevos opcionales en `esperado.json`:** `vara` (por campo), `fuera_de_plano` (lo que el taller agregó y no está dibujado), `piezas[]` (`{l, a, cant}` en metros).
- Servicios con brief reconstruido (c09–c12) quedan `vara.servicios = dudosa`.

**Antes de medir:** `bench_planos.py` verifica que `PLANOS_MODEL` y `ANTHROPIC_MODEL` existan y aborta si dan 404 (un modelo caído hacía que los casos salieran "Both models failed" y parecieran un fallo de lectura). Una corrida con error vale 0 en el puntaje y se cuenta en la columna "fallas". Concurrencia máxima 6 (`BENCH_CONCURRENCIA`).

## Regresiones

- `--base bench-planos/lineas-base/casos.json` compara contra la línea base y sale con código 1 si algún caso regresa. La línea base actual (94,2 %, N=5, modelos de producción, 11/12/2026: vara nueva de c03 con zócalo y faldones, `fuera_de_plano` descontado; c03 es inestable, 10 a 36 %) se actualiza a mano cuando el equipo acepta un nuevo piso: correr con `--puntuar`, copiar el `.casos.json` generado a `lineas-base/casos.json` y commitearlo con el motivo.
- No hay CI para el banco (decisión de Javi, 05/12): se corre a mano con el skill `efectividad-lectura-planos` cuando un cambio toca la lectura.

## Planos manuscritos

Decisión de Javi (04/12): un croquis a mano no es una entrada confiable y el sistema no debe adivinar sus dígitos. c04 queda en el banco como caso conocido pero **fuera del número oficial** (m² y piezas con vara dudosa). Se probó releer cada cota con un recorte ampliado y no sirve como verificador general (en planos densos toma cotas vecinas y marcaría de más).

El reporte incluye `tokens_por_corrida` (entrada y salida, para estimar costo con el precio vigente del modelo) y `latencia_corrida_s` (media y máxima por corrida del despiece; no incluye el cálculo ni la subida del plano).

## Confiabilidad del número

- **Servicios:** `servicios-sistema/<cNN>.json` guarda lo que cobra el sistema (descripción y cantidad, sin precios) para cada caso con `servicios` en su `esperado.json`. c10: captura de producción; c13: calculador local con los inputs reales y las notas del plano (no incluye el paso del modelo que arma los inputs). Se refrescan corriendo el caso de punta a punta (runner de Playwright) y bajando el presupuesto. Peso de Servicios en el global: 30 % × casos medidos / 8 (tope 8).
- **Fallas de la API:** cada corrida registra errores y timeouts de la API. Si los hay, se reintenta hasta 2 veces; si sigue, se descarta del puntaje y se cuenta en la columna `infra` (no es un error de lectura). Concurrencia por defecto 3.
- **Ruido del modelo:** c02, c03 y c05 son inestables por naturaleza (media y mínimo lo muestran). Para decidir un cambio, comparar contra la línea base con `--base` y N=5.
- **Línea base** (04/12): 96,4 % global, piso 90,1 %, 13 casos, N=5, modelos de producción.

## Estabilidad de c02/c03/c05 (04/12)

La varianza venía de que el modelo parte una L/U en rectángulos de formas equivalentes y el código derivaba el zócalo y los m² de la forma elegida. Se agregó una regla fija sin costo (`_esquina_por_cotas`, `_sin_cabecera_duplicada`): si el largo libre de una pata más el ancho de otra da una cota del plano, la esquina se suma al zócalo trasero, igual que con `menos`. c02 pasó de 97,3 a 99,5–100 %; c01, c09, c10, c12 y c13 no cambiaron.

Pendientes medidos (no resueltos): c05 pierde una mesada en ~1 de 10 corridas; c03 todavía parte la cocina de 2–3 maneras (9,34 / 8,98 / 10,46 m²). La vara de c03 se corrigió el 05/12 con el presupuesto del taller (10,46 m²: 2 baños y la cocina completa, con la pata superior armada sumando cotas). El sistema la deja en blanco por regla («no adivinar») en ~8 de 10 corridas, por eso c03 puntúa ~49 %: es una decisión de producto abierta, no ruido.

## Cuánto cuesta medir (05/12)

- **Caché de prompt (siempre activo):** las N repeticiones de un caso mandan el mismo plano y prompt; las repeticiones leen la entrada del caché. Las corridas 0 de cada caso van primero para que el caché ya esté escrito.
- **`--batch`:** usa la Message Batches API (50 % más barata). Tarda unos minutos y no tiene timeouts. Ideal para el banco completo y la línea base.
- **`--inestables`:** solo c02, c03 y c05. Es el chequeo para un cambio de despiece; el banco completo con N=5 queda para cerrar un cambio o refrescar la línea base.
- El reporte muestra tokens leídos y escritos del caché.

## Banco del agente: del despiece confirmado a `calculate_quote` (07/12)

`bench_planos.py` mide la lectura. `api/scripts/bench_agente.py` mide lo que viene después y donde
está casi todo el gasto: el chat del agente con el despiece ya confirmado, hasta que llama a
`calculate_quote`. Compara variantes del loop sin tocar producción.

- **Cómo simula:** base SQLite en memoria por corrida (el script fuerza `DATABASE_URL` a sqlite antes de
  importar la app), catálogos de `api/catalog/`, red solo hacia `api.anthropic.com`, Drive y
  `generate_documents` bloqueados. `calculate_quote` corre de verdad (da los servicios).
- **Estado congelado** en `<caso>/agente/estado.json`: el presupuesto tal como queda después de subir
  plano + brief (con los chips de «Nuevo presupuesto») y confirmar la card de contexto. Sale de
  `--preparar`, que corre esos dos turnos reales una vez. Si la lectura no da las piezas del taller, se
  reemplazan por las del taller (lo que hace el operador en /despiece) y queda anotado en `preparado.nota`.
- **Turnos medidos** (iguales para todas las variantes, se corta en el primer cálculo):
  `[DUAL_READ_CONFIRMED]{}` → «Confirmo las piezas y medidas. Seguí con el Paso 2.» (los dos del front)
  → la respuesta del operador del caso (`<caso>/agente/operador.json`, sacada del presupuesto del taller)
  → «Sí, confirmo todo. Seguí con el cálculo.»
- **Puntaje:** el de `puntuar_planos.py` sobre las piezas que recibió `calculate_quote` (m², piezas,
  zócalo, faldón, en blanco) y los servicios del cálculo, más campo por campo contra
  `esperado.json → inputs_calculo` (material resuelto, localidad, colocación, piletas, anafe).
- **Regresión de B contra A:** el criterio del banco (`regresiones`, con A como base) más cualquier campo
  que B acierte en menos corridas que A.
- **Costo:** tokens y USD por vuelta y por modelo (Opus 5/25, Sonnet 3/15 por millón; caché escrito
  6,25 / 3,75; leído 0,50 / 0,30). «USD vueltas 0» suma la vuelta 0 de cada turno.

Variantes: **A** = actual (Opus en la vuelta 0 con plano de dibujo); **B** = `use_opus_after_despiece:
false` en `ai_engine` (vuelta 0 con `ANTHROPIC_MODEL` cuando ya hay `verified_context`). El default es
`true`: producción no cambia hasta que se decida.

```
cd api
python scripts/bench_agente.py --preparar c05        # una vez por caso nuevo
python scripts/bench_agente.py --n 1 --variantes A c05
python scripts/bench_agente.py --n 5 c05 c10         # A y B; reporte en resultados/<fecha>-agente.md
```

**Límites de la vara:** el plano viaja igual que en producción (la vuelta 0 lo ve), pero el estado previo
está congelado y la configuración `ai_engine` sale del archivo, no de la base de producción. Las
respuestas del operador son fijas: un operador real puede contestar distinto. Casos con plano de
dibujo y servicios cargados: c05 y c10 (los demás se suman con `--preparar` + `inputs_calculo`).

**Primera medición (07/12, N=5, agente claude-sonnet-4-6):** B empeora y no se adopta. c13: 97,1 → 89,6 %
(colocación en el cálculo 5/5 → 0/5; anafe bien 4/5 → 1/5, cobra agujero de anafe que el taller no
cobró); c10: 100 → 97,6 % (anafe 5/5 → 4/5); c05: A 68 (una corrida sin cálculo: el agente preguntó
zócalos los 4 turnos) y B 85. USD por corrida hasta el cálculo: A 0,383 / 0,410 / 0,461, B 0,372 / 0,285 /
0,212 (c05 / c10 / c13). Reportes en `resultados/20261207-161703-agente-n5.md` y `…-161637-agente-c13-n5.md`.
