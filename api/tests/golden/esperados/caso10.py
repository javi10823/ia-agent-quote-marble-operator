"""Esperados del caso 10 (G10: «en el mismo material que la cocina»), escritos a mano desde el brief y las reglas.

Brief: cocina en Silestone; la isla «en el mismo material que la cocina» y el lavadero «igual que la cocina» viajan con la
cocina (UN presupuesto A con tres ambientes); el baño en Negro Brasil es el presupuesto B.

Cuentas (precios congelados de tests/golden/entorno.py, IVA ×1,21; mismas fuentes que esperados/caso8.py):
- A: m² = 1,56 (cocina) + 2,00 (isla) + 0,72 (lavadero) = 4,28 (suma exacta, CLAUDE.md:165). Silestone 519 USD/m² → 4,28 × 519 = 2221,32 → 2221.
  Merma (solo sintéticos, media placa 2,10 m²): la regla escrita (calculation-formulas.md:124-131) no dice qué pasa con más m² que una
  media placa; se asume el siguiente múltiplo de la media placa: 3 × 2,10 = 6,30 − 4,28 = 2,02 ≥ 1 → sobrante 2,02 / 2 = 1,01 m² × 519
  = 524,19 → 524. (Esa suposición es del autor de este esperado; si el dueño define otra cosa, este número cambia.)
- Servicios de A, uno por cada respuesta del Paso 2: pegado de pileta en la cocina y en el lavadero = 2 (65.147 c/u = 130.294);
  anafe solo en la cocina = 1 (43.097). Colocación 4,28 × 60.135 = 257.377,8 → 257.378. Flete de Rosario 52.000, en A.
- B: baño 1,20 × 0,50 = 0,60 m² × 275 = 165 ; un agujero de apoyo 43.097 ; colocación mínima 1 m² = 60.135 ; sin flete (una vez por obra).
"""
BRIEF = ("Cliente: Cliente Prueba · Plazo: 30 días\n"
         "cocina 2,60 x 0,60 en silestone blanco norte\n"
         "isla 2 x 1 en el mismo material que la cocina\n"
         "lavadero 1,20 x 0,60 igual que la cocina\n"
         "baño 1,20 x 0,50 en granito negro brasil, en rosario")
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": "Sí", "borde": "No lleva"}},
         {"clave": "isla", "respuestas": {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}},
         {"clave": "lavadero", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva"}},
         {"clave": "bano", "respuestas": {"pileta": "De apoyo", "zocalo": "No lleva"}}]
