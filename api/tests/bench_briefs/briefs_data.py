"""10 briefs adversariales (texto, sin plano). Se mandan con \r\n como el navegador."""

CASES = [
    # 1 · alternativas: mismas piezas en dos materiales, Johnson, anafe, zocalo, Funes en prosa, tel adentro
    ("Cliente: Fernandez de la Riva · Ambiente: Cocina · Plazo: 30 dias",
     """la obra es en Funes, casa de Martin Fernandez de la Riva tel 341 6123456
cotizar mesada de cocina en silestone blanco norte y en granito negro brasil
- tramo 1: 2,40 x 0,62
- tramo 2: 1.2x.6
- isla 180x90 cm con 2 patas laterales de 0,90 alto
zocalo de 5cm en los tramos contra la pared
pileta johnson simple en el tramo 1, anafe 4 hornallas en tramo 2
con colocacion"""),

    # 2 · piezas distintas por material, sin zocalos en baño, descuento arquitecta, plazo en semanas
    ("Cliente: Arq. Valeria Pozzi Llorens · Ambiente: Cocina, baño y lavadero · Plazo: 4 semanas",
     """obra en Pueblo Esther, lote 45. Aplicar descuento arquitecta
COCINA silestone blanco norte:
mesada 3,10 x 0,62 con zocalo trasero
mesada 1,50 x 0,62 en L
pileta empotrada del cliente, anafe si
BAÑO marmol carrara extra:
vanitory 1,20 x 0,50 sin zocalos, bacha de apoyo
LAVADERO granito gris mara:
mesada 1,40 x 0,60 con zocalo 10 cm
pileta de apoyo"""),

    # 3 · isla con patas y faldon en dekton, cocina en purastone, alzada
    ("Cliente: Juan Ignacio Sosa Bianchi · Ambiente: Cocina con isla · Plazo: 45 dias",
     """Obra: Casa Sosa - Roldan
cocina perimetral en purastone blanco paloma:
  - mesada 2,80 x 0,60
  - mesada 1,95 x 0,60
  - alzada entre alacenas 2,80 x 0,55
  - pileta empotrada johnson doble, anafe
isla en dekton laurent 12mm:
  - tapa 2,20 x1 metro
  - 2 patas de 1,00 x 0,90 (alto)
  - faldon perimetral de 10 cm
sin zocalos en ninguna pieza
flete y colocacion"""),

    # 4 · material inexistente + gris mara
    ("Cliente: Rodriguez Peña Hnos · Ambiente: Quincho y baño · Plazo: 20 dias",
     """Ibarlucea, quincho nuevo. mail: rpena@gmail.com
quincho en cuarzo blanco estelar: mesada parrilla 2,60x0,70 + mesada lateral 1,10 x 0,70, zocalo 7 cm atras, pileta de apoyo, sin anafe
baño granito gris mara: vanitory 0,90 x 0,48, con zocalo, bacha integrada"""),

    # 5 · medidas ambiguas
    ("Cliente: Gomez · Ambiente: Cocina y baño · Plazo: 30 dias",
     """cocina en silestone blanco zeus mesada 2,20 x1 metro?? o 2,20 x 0,62 confirmar, otra de 1,5 , zocalo 3.4, alzada 2,2 alto 60?
baño purastone statuario mesada 0.8 x .5 y otra 80 x 50 (son 2 iguales o la misma?)
rosario"""),

    # 6 · tres materiales, material solo para un sector, pileta integrada/apoyo/empotrada, localidad rara, mail
    ("Cliente: Estudio Ledesma & Asoc. · Ambiente: Casa completa · Plazo: 6 semanas",
     """Obra en Gral Lagos. contacto: ledesma.arq@hotmail.com / 3415-998877
Cocina: silestone blanco norte, mesada 3,30 x 0,62 y 1,80 x 0,62, pileta integrada en silestone, anafe, zocalo 5 cm
Lavadero: granito negro brasil, mesada 1,20 x 0,60, pileta empotrada johnson, zocalo
Solo el baño en neolith nero: vanitory 1,00 x 0,50 con bacha de apoyo, sin zocalo
descuento arquitecta 8%"""),

    # 7 · alternativas con tres materiales, sin zocalos en isla
    ("Cliente: Paula Martinez Correa · Ambiente: Cocina · Plazo: 25 dias",
     """cotizar cocina en granito gris mara, negro brasil o silestone blanco norte
mesada en L: 2,50 x 0,60 + 1,60 x 0,60
zocalo 5 cm en todo el perimetro de la L
isla 2,00 x 0,95 sin zocalos
alzada detras del anafe 0,90 x 0,60
anafe + pileta empotrada
rosario centro, con colocacion"""),

    # 8 · cliente con apellido compuesto, la obra es en Funes, dos baños, plazo en semanas
    ("Cliente: Arq. Maria Laura Gomez Ibañez · Ambiente: Cocina, lavadero y 2 baños · Plazo: en 3 semanas",
     """la obra es en Funes (barrio Kentucky). descuento arquitecta
cocina y lavadero en silestone blanco norte, baños en marmol carrara:
cocina mesada 3,00 x 0,62 c/ zocalo, pileta johnson doble, anafe
lavadero 1,30 x 0,60 pileta de apoyo
baño principal vanitory 1,40 x 0,52 x2 bachas de apoyo
baño visitas vanitory 0,70 x 0,45 bacha apoyo
sin zocalos en los baños"""),

    # 9 · localidad fuera de zona, dekton sin color, frentin, sin anafe, zocalo 10
    ("Cliente: Bustos · Ambiente: Cocina y lavadero · Plazo: 35 dias",
     """obra en Venado Tuerto
cocina purastone gris zen: mesada 2,70 x 0,62 + 0,90 x 0,62, frentin 5 cm al frente de ambas, zocalo 10 cm, pileta empotrada, SIN anafe
lavadero en dekton: 1,10 x 0,60 con zocalo 10cm y pileta de apoyo
con colocacion"""),

    # 10 · un solo parrafo, formatos mezclados, quincho, cel
    ("Cliente: Ruiz Diaz · Ambiente: Cocina y quincho · Plazo: 30 dias",
     """cap. bermudez cel 341 555-1234 cocina granito negro brasil mesada 1.9x.62 y 2,35 x 0,62 zocalo 5, anafe a gas, la pileta la pone el cliente bajo mesada; quincho en gris mara mesada parrilla 230x65 cm, mesada 1,2x0,65, zocalo 7cm, pileta de apoyo. colocacion en ambos."""),
    # 11 · el brief real de Javi (11/12): dos materiales, silestone y «y en negro brasil», isla, pileta integrada
    ("Cliente: pepe · Ambiente: cocina · Plazo: 1 mes",
     "mesada de 2,50 x 0,60 e isla de 2,20 x 1 metro en silestone blanco norte y en negro brasil con pileta integrada con anafe en rosario con colocacion"),
]


def message(i: int) -> str:
    chips, body = CASES[i]
    return (chips + "\n\n" + body).replace("\n", "\r\n")
