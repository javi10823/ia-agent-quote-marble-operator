"""Esperados del caso 4 (bug #3: la obra nunca es el material ni el ambiente del chip), escritos a mano.

Regla (api/CONTEXT.md y config `{cliente} - {localidad}`): la obra por defecto es «{cliente} - {localidad}». Sin localidad
la obra queda VACÍA y el pedido pide la localidad (decisión del dueño). Con «Obra:» explícita se respeta."""
CUERPO = ("cocina 2,60 x 0,60 e isla 2 x 1 en silestone blanco norte y baño vanitory 1,20 x 0,50 en granito negro brasil")
BRIEF_CHIP_AMBIENTE = "Cliente: Cliente Prueba · Ambiente: cocina · Plazo: 30 días\n" + CUERPO + ", en rosario"
BRIEF_SIN_LOCALIDAD = "Cliente: Cliente Prueba · Plazo: 30 días\n" + CUERPO
BRIEF_CON_OBRA = "Cliente: Cliente Prueba · Plazo: 30 días\nObra: Casa Prueba\n" + CUERPO + ", en rosario"
