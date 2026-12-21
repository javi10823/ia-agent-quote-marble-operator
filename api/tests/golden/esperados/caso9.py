"""Esperados del caso 9 (G9: el modelo marca «edificio»), escritos a mano desde el brief y las reglas.

`is_edificio` lo decide el operador, no el modelo (edificio_authority.py). Se prueba con el brief del caso 5 (12 mesadas de
1,50 × 0,60 con pileta y anafe cada una):
- 9a: el brief dice «Constructora» y «Edificio» (señales fuertes) y el modelo manda is_edificio=true → se acepta. Un edificio
  no lleva colocación (CLAUDE.md, Edificios), cobra 12 piletas y 12 anafes y los fletes por defecto de la config
  (`building.fletes_por_defecto`, que el test lee de la config congelada: no se copia el número acá).
- 9b: el mismo pedido SIN ninguna palabra fuerte («Cliente Prueba», «Obra Prueba») y el modelo igual manda is_edificio=true →
  el modelo no promueve solo: queda en obra particular (con colocación y un solo flete).
No se afirman precios unitarios de edificio (MO ÷ 1,05): ya los cubre la prueba de aprobados 023.
"""
BRIEF_SIN_PALABRAS = ("Cliente: Cliente Prueba · Obra: Obra Prueba\n"
                      "12 mesadas de cocina de 1,50 x 0,60 en granito gris mara, cada una con pileta y anafe, en rosario")
