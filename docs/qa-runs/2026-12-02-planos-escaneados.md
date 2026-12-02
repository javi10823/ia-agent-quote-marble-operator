# Prueba automática de planos escaneados · 02/12/2026

5 planos simples (imagen sin texto), 3 corridas cada uno, contra producción, sin ninguna corrección humana. Medido con un corredor Playwright (brief + plano → despiece → cálculo) y comparado contra lo esperado. Presupuestos de prueba con sufijo "R1…R6".

Planos: p1 L simple · p2 recta en mm con pileta de apoyo y zócalo · p3 U con isla · p4 cocina + lavadero · p5 baño en L con cotas seguidas (59+60), frentín, regrueso, corte 45 y pileta de apoyo (rotado, borroso, con ruido).

## Antes del arreglo (corridas 1-3)
| Plano | Piezas exactas | Servicios | Nota |
|---|---|---|---|
| p1 | 3/3 | 3/3 | totales $331.027 (×2) y $328.021: el m² de colocación salió 2,84 / 2,79 |
| p2 | 3/3 | 1/3 | 2 corridas cobraron "agujero y pegado" con "Pileta de apoyo" escrito en el plano |
| p3 | 3/3 (2 VERIFICAR) | sin cálculo | el agente preguntó por zócalos y esperó respuesta |
| p4 | 3/3 | 3/3 | |
| p5 | 1/3 | 0/3 | armado con la cota equivocada como profundidad (2 de 3), en estado CONFIRMADO; apoyo mal cobrado |

Ninguna corrida cayó al lector viejo.

## Causas y arreglos (PR 639)
1. **Pileta de apoyo en el plano**: el tipo de pileta se decide por el texto del pedido; lo escrito en el dibujo no entraba. Ahora la transcripción copia las notas del plano y el guard las suma al texto.
2. **Profundidad / cotas seguidas**: el prompt del armado explica que la profundidad es la cota chica repetida y que cotas seguidas son un solo largo.
3. p3 no es un error: el agente pregunta lo que el plano no dice (zócalos, pileta, patas de isla, frentín).

## Después del arreglo (corridas 4-6, p2, p3 y p5)
| Plano | Piezas exactas | Servicios | Resultado |
|---|---|---|---|
| p2 | 3/3 | 3/3 | total $462.898 las tres |
| p5 | 3/3 (1 VERIFICAR) | 3/3 | totales $275.274 / $303.639 / $303.639 |
| p3 | 3/3 (2 VERIFICAR) | 1/3 calcularon (r5 $492.189 + USD 2.865) | las otras 2 preguntaron pileta / patas de isla / frentín antes de calcular |

## Pendientes que quedan
- **p5 frentín**: la longitud varía (2,09 vs 2,59 ml) entre corridas; la decide el modelo. Falta una regla en código o confirmar con el operador.
- **p1**: variación de m² de colocación (2,84 / 2,79) sin explicar.
- **p3**: la pregunta es legítima, pero a veces se hace y a veces no; decidir si el cálculo debería usar defaults en vez de preguntar.
- El contexto (paso 2) sigue mostrando "Empotrada (INFERIDO)" en planos con pileta de apoyo; el cálculo ya cobra bien.
- Corte 45 (decisión de Javi): ver `docs/PLAN-2026-12-02.md`.
