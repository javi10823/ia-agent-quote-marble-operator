"""Esperados del caso 1, ESCRITOS A MANO desde el brief y las reglas (CLAUDE.md y api/rules/). Nada sale del sistema.

Cuentas (precios congelados de tests/golden/conftest.py, IVA ×1,21 de CLAUDE.md:158-159):
- m² de A = mesada 2,60×0,60 (1,56) + isla 2×1 (2,00) + zócalo 2,60×0,05 (0,13) + regrueso 2,60×0,05 (0,13) = 3,82.
  La regla vigente es api/rules/calculation-formulas.md:85-87 («Regrueso … SI suma m²: ml_total × alto»). CLAUDE.md:165 no
  nombra el regrueso: la cuenta 3,69 de la nota original (sin regrueso) quedó corta; con la regla vigente es 3,82.
- colocación de A = m² TOTAL con zócalos (CLAUDE.md:166) = 3,82; la de B = max(0,60; 1,0) = 1 (calculation-formulas.md:195).
- precio unitario IVA: silestone floor(429×1,21)=519 ; negro brasil floor(228×1,21)=275 (USD); pegado pileta
  round(53840,17×1,21)=65147 ; anafe round(35617,36×1,21)=43097 ; colocación round(49698,65×1,21)=60135 ;
  regrueso round(13810,06×1,21)=16710 ; flete Rosario round(42975,21×1,21)=52000 ; agujero de apoyo = 43097.
- B: sin merma (Negro Brasil, CLAUDE.md:160); el flete de la obra se cobra solo en A (config flete.una_vez_por_obra).
"""
BRIEF = ("Cliente: Cliente Prueba · Plazo: 30 días\n"
         "cocina 2,60 x 0,60 e isla 2 x 1 en silestone blanco norte y baño vanitory 1,20 x 0,50 en granito negro brasil, en rosario")

# (letra, ambiente, pieza, dimensión, valor en m, fuente, fragmento literal, línea del brief, palabras que nombran el ambiente)
# fuente: "texto" (medida escrita en el brief) | "paso2:zocalo" | "paso2:borde" | "operador"
FILAS = [
    ("A", "cocina", "Mesada cocina", "largo", 2.60, "texto", "2,60 x 0,60", 1, ("cocina",)),
    ("A", "cocina", "Mesada cocina", "ancho", 0.60, "texto", "2,60 x 0,60", 1, ("cocina",)),
    ("A", "isla", "Isla", "largo", 2.00, "texto", "2 x 1", 1, ("isla",)),
    ("A", "isla", "Isla", "ancho", 1.00, "texto", "2 x 1", 1, ("isla",)),
    ("A", "cocina", "Zócalo trasero", "ml", 2.60, "paso2:zocalo", "Sí, 5 cm", None, ("cocina",)),
    ("A", "cocina", "Zócalo trasero", "alto", 0.05, "paso2:zocalo", "Sí, 5 cm", None, ("cocina",)),
    ("A", "cocina", "Regrueso frente", "ml", 2.60, "paso2:borde", "Regrueso", None, ("cocina",)),
    ("A", "cocina", "Regrueso frente", "alto", 0.05, "paso2:borde", "Regrueso", None, ("cocina",)),
    ("B", "bano", "Vanitory", "largo", 1.20, "texto", "1,20 x 0,50", 1, ("baño", "vanitory")),
    ("B", "bano", "Vanitory", "ancho", 0.50, "texto", "1,20 x 0,50", 1, ("baño", "vanitory")),
]
