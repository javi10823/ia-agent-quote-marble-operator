# Brief de referencia (complejo) y lo que tiene que salir

Cargar en **Nuevo presupuesto** con estos chips: Cliente `Estudio Prueba - Arq. Laura Test` · Ambiente `cocina con isla, lavadero y baño suite` · Plazo `30 días`.

```
Obra en Funes (casa nueva). Con colocación y flete a Funes. Descuento 5% arquitecta.

COCINA en Silestone Blanco Norte 20mm:
- Mesada tramo 1: 3,20 x 0,62
- Mesada tramo 2: 2,10 x 0,62
- Zócalo trasero 5,30 ml x 0,07
- Alzada corrida 3,20 x 0,60 con 2 tomas de corriente
- Isla 2,40 x 1,10 con faldón de 2,40 x 0,20
- Pileta Johnson Luxor S171 bajo mesada (agujero y pegado) y anafe (1 agujero)
- Regrueso frente 6,50 ml

LAVADERO en Granito Gris Mara:
- Mesada 1,60 x 0,60 con zócalo 1,60 x 0,10
- Pileta Johnson O340L empotrada

BAÑO SUITE en Purastone Blanco Paloma 20mm:
- Mesada 1,40 x 0,50 con zócalo 1,40 x 0,10 y faldón 1,40 x 0,15
- Bacha de apoyo (agujero)
```

## Resultado esperado: TRES presupuestos (uno por material), de la misma obra
El sistema calcula un solo material por presupuesto, así que un brief con 3 materiales tiene que generar 3 presupuestos enlazados (misma obra, mismo cliente), cada uno completo de la A a la Z. Ninguna pieza ni servicio puede quedar sin presupuesto, ni repetirse, ni aparecer en el material equivocado.

| # | Material (catálogo) | Piezas | Servicios |
|---|---|---|---|
| 1 | Silestone Blanco Norte 20mm | mesada 3,20×0,62 · mesada 2,10×0,62 · zócalo trasero 5,30 ml×0,07 · alzada 3,20×0,60 (tipo **alzada**, no zócalo) · isla 2,40×1,10 · faldón isla 2,40×0,20 | pileta Johnson **Luxor S171** (producto + pegado ×1) · anafe ×1 · tomas de corriente ×2 (hay alzada) · **regrueso 6,50 ml** (servicio por ml, NO es una pieza) · faldón 2,40 ml + corte a 45 4,80 ml · colocación · flete Funes · descuento 5% sobre material |
| 2 | Granito Gris Mara (→ GRISMARA «Extra 2 esp» por defecto, sin variante) | mesada 1,60×0,60 · zócalo 1,60 ml×0,10 | pileta Johnson **O340L** (producto + pegado ×1) · colocación · descuento 5% |
| 3 | Purastone Blanco Paloma 20mm | mesada 1,40×0,50 · zócalo 1,40 ml×0,10 · faldón 1,40×0,15 | agujero de **pileta de apoyo** ×1 (no pegado) · faldón 1,40 ml + corte a 45 2,80 ml · colocación · descuento 5% |

### Supuestos a confirmar con Javi (marcar en el informe si cambian)
- **Flete:** una sola vez por obra, en el presupuesto principal (los de Dux 7219/7220/7222 del mismo cliente y día cobran flete solo en el primero). Hasta que Javi confirme, el criterio por defecto es: flete en el primero, y los otros dos lo dicen en una nota.
- **Faldón** suma m² al material y cobra FALDON + CORTE45 (PR 576/577, igual que Dux).
- El mínimo de colocación (1 m²) se aplica por ambiente solo si el brief los separa en ambientes distintos.

### Cifras esperadas
Piezas, m² de material, líneas de mano de obra y totales de cada presupuesto: `python .claude/skills/marble-qa/scripts/golden_expected.py` (usa el calculador del repo con los datos de arriba; correrlo con `api/venv/bin/python`). Comparar cantidad por cantidad contra lo que muestra la app.

## Datos que tienen que quedar bien en TODOS los pasos
- Cliente: `Estudio Prueba - Arq. Laura Test` (sin «· Ambiente:» ni otros restos).
- Obra/Proyecto: coherente con el ambiente (no la primera línea del brief).
- Localidad: Funes · Plazo: 30 días · Tipo de obra: particular · Descuento 5%.
- El título, el breadcrumb, el estado y los m² del encabezado coinciden con el despiece y el cálculo.
