"""Esperados del caso 2 (bug #1: el modelo inventa un vanitory que el brief no mide), escritos a mano.

El brief NO trae medida del baño («la medida te la paso después»). El modelo (cassette) igual contesta un vanitory
0,60 × 0,50. Esperado: esa pieza se descarta, el baño queda «falta la medida» sin dimensiones, el pedido no se
confirma (422) y no hay ninguna vuelta del agente ni ningún importe. Después el operador carga 1200 × 550 mm:
queda 1,20 × 0,55 con fuente «operador» y el pedido se confirma (200)."""
BRIEF = ("cocina 2,60 x 0,60 en granito gris mara\n"
         "baño: vanitory en granito gris mara, la medida te la paso después\n"
         "en rosario")
INVENTADO = {"largo": 0.6, "prof": 0.5}      # lo que el modelo escribe sin que el brief lo diga
PASO2 = [{"clave": "cocina", "respuestas": {"pileta": "Empotrada", "zocalo": "No lleva", "anafe": "Sí", "borde": "No lleva"}},
         {"clave": "bano", "respuestas": {"pileta": "De apoyo", "zocalo": "No lleva"}}]
DATOS = {"cliente": "Cliente Prueba"}      # el brief no trae cliente: lo carga el operador en el Paso 2
