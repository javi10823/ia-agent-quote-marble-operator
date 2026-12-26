"""Esperados del caso 7 (G7: opciones de material), escritos a mano desde el brief y las reglas. Nada sale del sistema.

Brief: una cocina 2,60 × 0,60 «en silestone blanco norte o granito negro brasil». Decisión del dueño: cada opción de
material es un presupuesto distinto (A y B), con su propio flete y sus propios servicios.

Cuentas (precios congelados en tests/golden/entorno.py, IVA ×1,21 de CLAUDE.md:158-159; como en esperados/caso1.py):
- m² de cada opción = 2,60 × 0,60 = 1,56 (sin zócalo ni borde: Paso 2 los contesta «No lleva»). Colocación = 1,56 m².
- silestone: floor(429 × 1,21) = 519 USD/m² → 1,56 × 519 = 809,64 → 810 ; negro brasil: floor(228 × 1,21) = 275 → 1,56 × 275 = 429.
- pegado de pileta 65.147 y anafe 43.097 (uno de cada uno en cada opción) ; colocación 1,56 × 60.135 = 93.810,6 → 93.811 ;
  flete Rosario 52.000 en CADA opción (decisión 2) ; total pesos = 65.147 + 43.097 + 93.811 + 52.000 = 254.055.
- merma: solo sintéticos (CLAUDE.md:161): el Silestone de 1,56 m² deja 0,54 m² de desperdicio (< 1 m²: sin sobrante) y el
  Negro Brasil NUNCA tiene merma (CLAUDE.md:160).
"""
BRIEF = ("Cliente: Cliente Prueba · Plazo: 30 días\n"
         "cocina 2,60 x 0,60 en silestone blanco norte o granito negro brasil, en rosario")
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": "Sí", "borde": "No lleva"}}]
M2 = 1.56
TOTAL_ARS = 254055
TOTAL_USD = {"A": 810, "B": 429}
