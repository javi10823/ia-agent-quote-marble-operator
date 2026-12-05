---
name: efectividad-lectura-planos
description: Mide la efectividad de la lectura de planos (el «acierto %» del despiece) de planos contra el banco de presupuestos reales del taller (bench-planos/) gastando lo mínimo de API. Dos modos - `rapido` (solo los casos inestables c02/c03/c05 con N=10, para validar un cambio de despiece) y `completo` (los 13 casos, N=5, en lote al 50 %, para cerrar un cambio o refrescar la línea base). Usar cuando Javi diga «medí», «corré el banco», «cuánto da el acierto», «hay regresión?», o antes de mergear un cambio en scanned_plan_pieces, dual_reader, cotas_extractor o el prompt de planos.
---

# efectividad-lectura-planos · medir el despiece sin gastar de más

Entorno: `source /tmp/benv.sh` (clave de la API del banco) y `export ANTHROPIC_MODEL=claude-sonnet-4-6`; correr desde `api/` con el venv del repo. Detalle del puntaje y la línea base: `bench-planos/README.md`.

## Elegir el modo
- Mirá `git diff --name-only origin/main`.
- Solo tocó el armado/zócalos de piezas (`scanned_plan_pieces.py`, `notas_servicios.py`, `calculator.py`) → **rápido**.
- Tocó el prompt, `dual_reader`, `multi_crop_reader`, `cotas_extractor`, el rasterizado o los modelos → **completo** (afecta a todos los casos; no hay forma segura de acotarlo).
- Duda → completo.

## Modo rápido (solo lo que toca)
```bash
python scripts/bench_planos.py --inestables --n 10 --puntuar --base ../bench-planos/lineas-base/casos.json
```
Sin corrida suelta del resto: con N=1 no se distingue una regresión de la varianza del modelo (la base de 9 de 13 casos es «100 % estable» y una mala corrida saltaría como falsa alarma). Si el cambio puede afectar otros casos, pasá a completo. **No toca la línea base.**

## Modo completo
```bash
python scripts/bench_planos.py --n 5 --batch --puntuar --base ../bench-planos/lineas-base/casos.json
```
Mitad de precio, tarda ~5 min, sin timeouts. Imprime tokens y caché leído/escrito. Si dice «Regresiones: ninguna», mostrale a Javi las diferencias contra `lineas-base/casos.json` y **pedí su sí** antes de copiar `resultados/<stamp>.casos.json` a `lineas-base/casos.json` y commitear.

## Cómo leer el resultado
- Un caso con «estab.» baja (c02, c03, c05) es varianza del modelo: se juzga por media y mínimo con N≥5, no por una corrida.
- c04 (manuscrito) no cuenta para el número oficial.
- c03 puntúa ~49 % con la vara real del taller: es una decisión de producto abierta (README), no una regresión.
- Fallas de la API no puntúan: salen en la columna `infra`.
- Nunca informes un número sin decir N y qué casos corriste.
