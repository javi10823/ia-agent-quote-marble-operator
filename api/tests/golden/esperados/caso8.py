"""Esperados del caso 8 (G8: seis ambientes en dos materiales), escritos a mano desde el brief y las reglas.

Brief: tres ambientes en Silestone (cocina 2,60×0,60, isla 2×1, lavadero 1,20×0,60) y tres en Negro Brasil (baño 1,20×0,50,
baño 2 0,90×0,50, toilette 0,60×0,40), cada renglón con su material. Cada renglón es un ambiente y un presupuesto (A…F).

Cuentas (precios congelados de tests/golden/entorno.py, IVA ×1,21 de CLAUDE.md:158-159):
- m²: cocina 1,56 ; isla 2,00 ; lavadero 0,72 (Silestone: 4,28 en total, suma exacta sin redondear por pieza, CLAUDE.md:165).
  baño 0,60 ; baño 2 0,45 ; toilette 0,24 (Negro Brasil: 1,29 en total).
- USD/m²: silestone floor(429×1,21) = 519 ; negro brasil floor(228×1,21) = 275.
  cocina 1,56×519 = 809,64 → 810 ; isla 2×519 = 1038 ; lavadero 0,72×519 = 373,68 → 374 ;
  baño 0,6×275 = 165 ; baño 2 0,45×275 = 123,75 → 124 ; toilette 0,24×275 = 66.
- Merma (calculation-formulas.md:124-131, solo sintéticos, ref. media placa 2,10 m² para Silestone): cocina 2,10−1,56 = 0,54 y
  isla 2,10−2,00 = 0,10 son < 1 → sin sobrante; lavadero 2,10−0,72 = 1,38 ≥ 1 → sobrante 1,38/2 = 0,69 m² × 519 = 358,11 → 358.
  Negro Brasil nunca tiene merma (CLAUDE.md:160).
- Mano de obra: pegado de pileta 65.147 (cocina y lavadero: 2 en total) ; anafe 43.097 (solo la cocina: 1) ;
  agujero de apoyo 43.097 (los tres baños: 3) ; colocación = m² con mínimo de 1 (calculation-formulas.md:195):
  cocina 1,56×60.135 = 93.810,6 → 93.811 ; isla 2×60.135 = 120.270 ; lavadero, baños 1×60.135.
- Flete de Rosario 52.000: UNA vez por obra, en el presupuesto principal (A) (config flete.una_vez_por_obra).
- Zócalo y borde: Paso 2 contesta «No lleva» → ninguna pieza de zócalo ni de regrueso.
"""
BRIEF = ("Cliente: Cliente Prueba · Plazo: 30 días\n"
         "cocina 2,60 x 0,60 en silestone blanco norte\n"
         "isla 2 x 1 en silestone blanco norte\n"
         "lavadero 1,20 x 0,60 en silestone blanco norte\n"
         "baño 1,20 x 0,50 en granito negro brasil\n"
         "baño 2 0,90 x 0,50 en granito negro brasil\n"
         "toilette 0,60 x 0,40 en granito negro brasil, en rosario")
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": "Sí", "borde": "No lleva"}},
         {"clave": "isla", "respuestas": {"pileta": "No lleva", "anafe": "No", "borde": "No lleva"}},
         {"clave": "lavadero", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva"}},
         {"clave": "bano", "respuestas": {"pileta": "De apoyo", "zocalo": "No lleva"}},
         {"clave": "bano-2", "respuestas": {"pileta": "De apoyo", "zocalo": "No lleva"}},
         {"clave": "bano-3", "respuestas": {"pileta": "De apoyo", "zocalo": "No lleva"}}]
AMBIENTES = ["cocina", "isla", "lavadero", "bano", "bano-2", "bano-3"]
# letra: (ambiente, m², total USD del material, pegados de pileta, anafes, agujeros de apoyo, colocación $, sobrante USD o None)
POR_LETRA = {
    "A": ("cocina", 1.56, 810, 1, 1, 0, 93811, None),
    "B": ("isla", 2.00, 1038, 0, 0, 0, 120270, None),
    "C": ("lavadero", 0.72, 374, 1, 0, 0, 60135, 358),
    "D": ("bano", 0.60, 165, 0, 0, 1, 60135, None),
    "E": ("bano-2", 0.45, 124, 0, 0, 1, 60135, None),
    "F": ("bano-3", 0.24, 66, 0, 0, 1, 60135, None),
}
FLETE = 52000
