"""Esperados del caso 5 (bug #4: «12 mesadas» se leían como 1), escritos a mano desde el brief.

12 mesadas de 1,50 x 0,60: 1,50 × 0,60 = 0,90 m² por unidad; 12 × 0,90 = 10,80 m² (CLAUDE.md:165, suma exacta).
«cada una con pileta y anafe» = 12 piletas y 12 anafes. Aunque el modelo se equivoque en el cálculo y pase pileta_qty 1,
el Paso 2 / el brief mandan (`aplicar_servicios_a_inputs` toma el máximo).
OJO (decisión del dueño): la palabra «edificio» en un brief de TEXTO no activa el modo edificio (sin colocación,
MO ÷ 1,05, flete por cantidad de piezas): hoy sale `is_edificio` falso. Este caso mide lo que pasa HOY, no lo arregla."""
BRIEF = ("Cliente: Constructora Prueba · Obra: Edificio Prueba\n"
         "12 mesadas de cocina de 1,50 x 0,60 en granito gris mara, cada una con pileta y anafe, en rosario")
BRIEF_UNA = ("Cliente: Constructora Prueba · Obra: Edificio Prueba\n"
             "mesada de cocina de 1,50 x 0,60 en granito gris mara, con pileta y anafe, en rosario")
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": "Sí", "borde": "No lleva"}}]
