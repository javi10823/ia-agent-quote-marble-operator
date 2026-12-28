"""Esquema declarativo de los campos de Configuración que el operador puede editar.

Una sola lista (CAMPOS) dice qué se edita, dónde vive en config.json, cómo se valida y cómo se
llama en pantalla. Agregar un campo nuevo es agregar una línea acá: el endpoint, la validación y
la etiqueta «editable en pantalla» de Reglas de negocio salen de esta lista.

`id` conserva la clave plana que ya usaba la pantalla (ConfigEditableFields), para no romper nada.
"""
from __future__ import annotations

import json
import string
from dataclasses import dataclass
from pathlib import Path

# Los textos largos del PDF se toman del archivo como «el valor de siempre» (una sola copia).
_ARCHIVO = json.loads((Path(__file__).resolve().parents[3] / "catalog" / "config.json").read_text(encoding="utf-8"))

from app.modules.quote_engine.pileta_tipo import VARIANTES_INTEGRADA  # noqa: E402
from app.modules.quote_engine.skip_flete_text import _EXPLICITAS as _FLETE_SIN, _RETIRA_EL_CLIENTE as _FLETE_RETIRA  # noqa: E402

_MODOS_FLAG = ("off", "shadow", "enforce")
_SERVICIOS_AMBIENTE = ("pileta", "zocalo", "anafe")
_VIG = _ARCHIVO["vigia"]
_MP = _ARCHIVO["modelo_propio"]

# Tipos de campo
METROS = "metros"
NUMERO = "numero"
PORCENTAJE = "porcentaje"
TEXTO = "texto"
SI_NO = "si_no"
TEXTO_LARGO = "texto_largo"   # texto de varias líneas (condiciones del PDF)
LINEAS = "lineas"             # lista de textos, uno por línea (ítems de las condiciones de edificio)
LISTA = "lista"   # lista de palabras (materiales): se guarda como lista de textos en minúscula


@dataclass(frozen=True)
class Seccion:
    id: str
    titulo: str
    abierta: bool


@dataclass(frozen=True)
class Campo:
    id: str
    ruta: str            # ruta con puntos dentro de config.json, ej. "discount.imported_percentage"
    seccion: str
    etiqueta: str
    tipo: str
    defecto: object      # el valor de siempre: lo que usa el sistema si la clave no está
    ayuda: str = ""
    minimo: float | None = None
    maximo: float | None = None
    paso: float | None = None
    # Oculto: la pantalla de producción no lo muestra todavía (la clave está, pero se decide aparte).
    oculto: bool = False
    # Textos con {variables}: solo se aceptan estas (otra rompería la generación del PDF).
    variables: tuple[str, ...] | None = None
    # Listas con un conjunto cerrado de valores (ej. los servicios que se preguntan por ambiente).
    permitidos: tuple[str, ...] | None = None
    # Código que tiene que existir en este catálogo (ej. «labor»): lo chequea el PATCH, que sí ve el catálogo.
    catalogo: str | None = None


SECCIONES: tuple[Seccion, ...] = (
    Seccion("mesada", "Defaults de mesada", True),
    Seccion("operativos", "Defaults operativos", True),
    Seccion("descuentos", "Descuentos", False),
    Seccion("costing", "Costing", False),
    Seccion("edificios", "Edificios", False),
    Seccion("materiales", "Materiales y placas", False),
    Seccion("paso2", "Paso 2: datos del pedido", False),
    Seccion("mano_de_obra", "Códigos de mano de obra", False),
    Seccion("avanzado", "Avanzado: IA y modo taller", False),
    Seccion("pdf", "Textos del PDF", False),
    Seccion("vigia", "Avisos de medidas raras", False),
    Seccion("datos_ia", "Datos de la IA", False),
    Seccion("modelo_propio", "¿Conviene un modelo propio?", False),
)

_DESC_AYUDA = "Este % aplica tanto al descuento arquitecto como al descuento cantidad por volumen, según moneda del material."

CAMPOS: tuple[Campo, ...] = (
    # ─── Defaults de mesada ───────────────────────────────────────────
    Campo("default_zocalo_height", "measurements.default_zocalo_height", "mesada", "Alto de zócalo (m)", METROS, 0.05,
          "Default master D'Angelo = 5cm", 0.01, 0.30, 0.01),
    Campo("default_alzada_height", "measurements.default_alzada_height", "mesada", "Alto de alzada (m)", METROS, 0.6,
          "Default cuando brief no especifica = 60cm", 0.05, 1.5, 0.01),
    Campo("default_faldon_height", "measurements.default_faldon_height", "mesada", "Alto de faldón (m)", METROS, 0.05,
          "Cuando el plano no lo escribe. Estándar de cocina = 5cm", 0.01, 0.50, 0.01),
    Campo("default_pata_height", "measurements.default_pata_height", "mesada", "Alto de patas de isla (m)", METROS, 0.9,
          "Cuando no se pregunta el alto de las patas de la isla se asume este. Estándar = 90cm", 0.30, 1.2, 0.01),
    Campo("default_depth", "measurements.default_depth", "mesada", "Profundidad de mesada (m)", METROS, 0.6,
          "Default 60cm cuando brief no aclara", 0.20, 1.5, 0.01),
    # ─── Defaults operativos ──────────────────────────────────────────
    Campo("forma_pago", "defaults.forma_pago", "operativos", "Forma de pago default", TEXTO, "Contado",
          "Texto que aparece en el PDF"),
    Campo("colocacion_particulares", "defaults.colocacion_particulares", "operativos",
          "Colocación incluida para particulares", SI_NO, True,
          "Edificios siempre van sin colocación (regla aparte)"),
    Campo("sin_pileta_cobra_agujero", "defaults.sin_pileta_cobra_agujero", "operativos",
          "\"Sin pileta\" sigue cobrando el agujero", SI_NO, True,
          "Sí: \"sin pileta\" significa que el cliente la trae (se cobra el agujero y pegado). "
          "No: no hay pileta y no se cobra nada de pileta."),
    Campo("patas_solo_escritas", "despiece_summary.preguntas.isla_patas.solo_si_estan_escritas", "operativos",
          "Patas de la isla: preguntar solo si se nombran", SI_NO, True,
          "Sí: solo se pregunta si el plano o el pedido hablan de patas. No: se pregunta en todo pedido con isla."),
    # ─── Descuentos ───────────────────────────────────────────────────
    Campo("discount_imported_percentage", "discount.imported_percentage", "descuentos", "Descuento material importado %",
          PORCENTAJE, 5, _DESC_AYUDA, 0, 50, 0.5),
    Campo("discount_national_percentage", "discount.national_percentage", "descuentos", "Descuento material nacional %",
          PORCENTAJE, 8, _DESC_AYUDA, 0, 50, 0.5),
    Campo("discount_building_percentage", "discount.building_percentage", "descuentos", "Descuento edificio %",
          PORCENTAJE, 18, "Aplicado cuando es_edificio=true Y m² ≥ Edificio mínimo m².", 0, 50, 0.5),
    Campo("discount_building_min_m2_threshold", "discount.building_min_m2_threshold", "descuentos", "Edificio mínimo m²",
          NUMERO, 15, "Umbral para que el descuento edificio se aplique automáticamente.", 0, 100, 1),
    Campo("discount_min_m2_threshold", "discount.min_m2_threshold", "descuentos",
          "Cantidad mínimo m² (no-arquitecto/no-edificio)", NUMERO, 6,
          "Umbral para que el descuento por cantidad se aplique automáticamente (regla > 6m²).", 0, 100, 1),
    # ─── Costing ──────────────────────────────────────────────────────
    Campo("merma_small_piece_threshold_m2", "merma.small_piece_threshold_m2", "costing", "Umbral merma (m²)", NUMERO, 1.0,
          "Piezas por debajo de este umbral se consideran retazos a efectos de merma.", 0, 10, 0.1),
    Campo("colocacion_min_quantity", "colocacion.min_quantity", "costing", "Colocación: mínimo cobrado (m²)", NUMERO, 1.0,
          "Si la obra mide menos que esto, igual se cobra este mínimo de colocación.", 0, 10, 0.1),
    Campo("merma_fraccion_sobrante", "merma.fraccion_sobrante", "costing", "Parte del desperdicio que se cobra como sobrante",
          NUMERO, 0.5, "0,5 = la mitad del desperdicio, al mismo precio del material. 0 = no se cobra sobrante.", 0, 1, 0.05),
    Campo("flete_fraccion_pulido_extra", "flete.fraccion_pulido_extra", "costing", "Pulido de cantos extra (parte del flete)",
          NUMERO, 0.5, "En localidades lejanas con colocación se suma un pulido que cuesta esta parte del flete (0,5 = la mitad).", 0, 1, 0.05),
    Campo("regrueso_alto_m", "measurements.regrueso_alto_m", "mesada", "Material por metro de regrueso (m)", METROS, 0.05,
          "Si el regrueso viene sin piezas en el despiece, se suman metros × este valor al material. Estándar = 5cm", 0.01, 0.20, 0.01),
    Campo("dos_tramos_desde_m", "measurements.dos_tramos_desde_m", "mesada", "Largo desde el que dice «2 tramos» (m)", METROS, 3.0,
          "Las mesadas de este largo o más llevan la leyenda «SE REALIZA EN 2 TRAMOS» (no en edificios).", 1.5, 6.0, 0.1),
    Campo("discount_operador_min_pct", "discount.operador_min_pct", "descuentos", "Descuento del operador: mínimo %", NUMERO, 1,
          "Un descuento escrito en el pedido por debajo de este % se descarta.", 0, 99, 1),
    Campo("discount_operador_max_pct", "discount.operador_max_pct", "descuentos", "Descuento del operador: máximo %", NUMERO, 50,
          "Un descuento escrito en el pedido por encima de este % se descarta y se avisa.", 1, 99, 1),
    Campo("edificio_fletes_por_defecto", "building.fletes_por_defecto", "edificios", "Edificio: viajes de flete por defecto", NUMERO, 4,
          "En obras de edificio se cobran siempre estos viajes (no depende de las piezas); el operador edita la cantidad o agrega fletes.", 1, 50, 1),
    # ─── Materiales y placas (el calculador los lee en cada uso desde el PR «4b») ─────────────
    Campo("materiales_sinteticos", "materials.sinteticos", "materiales", "Materiales sintéticos (llevan merma)", LISTA,
          ["silestone", "dekton", "neolith", "puraprima", "purastone", "laminatto"],
          "Familias separadas por coma. Solo estas tienen merma; la piedra natural (granito, mármol) nunca."),
    Campo("materiales_sinterizados", "materials.sinterizados", "materiales", "Materiales sinterizados (SKU propios de mano de obra)", LISTA,
          ["dekton", "neolith", "puraprima", "laminatto"],
          "Familias separadas por coma. Usan sus propios SKU de pegado, anafe, colocación, faldón y tomas."),
    Campo("materiales_merma_media_placa", "materials.merma_media_placa", "materiales", "Merma contra media placa", LISTA, ["silestone"],
          "El desperdicio se calcula contra media placa."),
    Campo("materiales_merma_placa_entera", "materials.merma_placa_entera", "materiales", "Merma contra placa entera", LISTA,
          ["purastone", "puraprima", "dekton", "neolith", "laminatto"], "El desperdicio se calcula contra placa entera."),
    Campo("placa_estandar_m2", "plate_sizes.estandar.m2", "materiales", "Placa estándar (m²)", NUMERO, 4.2,
          "Silestone y Purastone. Un material nuevo que no figure en el mapa de placas usa 4,2 m².", 1, 20, 0.01),
    Campo("placa_especial_m2", "plate_sizes.especial.m2", "materiales", "Placa especial (m²)", NUMERO, 5.12,
          "Dekton, Neolith, Puraprima y Laminatto.", 1, 20, 0.01),
    # ─── Ambientes del Paso 2: cómo se reconoce cada uno y qué se pregunta (la copia de «lo de siempre» es config.json) ───
    Campo("amb_cocina_sinonimos", "contexto.ambientes.cocina.sinonimos", "paso2", "Cocina: palabras con las que se reconoce", LISTA, _ARCHIVO["contexto"]["ambientes"]["cocina"]["sinonimos"],
          "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «cocina»."),
    Campo("amb_cocina_servicios", "contexto.ambientes.cocina.servicios", "paso2", "Cocina: qué se pregunta", LISTA, _ARCHIVO["contexto"]["ambientes"]["cocina"]["servicios"],
          "Se pregunta por cada cocina: pileta, zocalo y/o anafe.", permitidos=_SERVICIOS_AMBIENTE),
    Campo("amb_bano_sinonimos", "contexto.ambientes.bano.sinonimos", "paso2", "Baño: palabras con las que se reconoce", LISTA, _ARCHIVO["contexto"]["ambientes"]["bano"]["sinonimos"],
          "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «baño»."),
    Campo("amb_bano_servicios", "contexto.ambientes.bano.servicios", "paso2", "Baño: qué se pregunta", LISTA, _ARCHIVO["contexto"]["ambientes"]["bano"]["servicios"],
          "Se pregunta por cada baño: pileta, zocalo y/o anafe.", permitidos=_SERVICIOS_AMBIENTE),
    Campo("amb_lavadero_sinonimos", "contexto.ambientes.lavadero.sinonimos", "paso2", "Lavadero: palabras con las que se reconoce", LISTA, _ARCHIVO["contexto"]["ambientes"]["lavadero"]["sinonimos"],
          "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «lavadero»."),
    Campo("amb_lavadero_servicios", "contexto.ambientes.lavadero.servicios", "paso2", "Lavadero: qué se pregunta", LISTA, _ARCHIVO["contexto"]["ambientes"]["lavadero"]["servicios"],
          "Se pregunta por cada lavadero: pileta, zocalo y/o anafe.", permitidos=_SERVICIOS_AMBIENTE),
    Campo("amb_quincho_sinonimos", "contexto.ambientes.quincho.sinonimos", "paso2", "Quincho: palabras con las que se reconoce", LISTA, _ARCHIVO["contexto"]["ambientes"]["quincho"]["sinonimos"],
          "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «quincho»."),
    Campo("amb_quincho_servicios", "contexto.ambientes.quincho.servicios", "paso2", "Quincho: qué se pregunta", LISTA, _ARCHIVO["contexto"]["ambientes"]["quincho"]["servicios"],
          "Se pregunta por cada quincho: pileta, zocalo y/o anafe.", permitidos=_SERVICIOS_AMBIENTE),
    Campo("amb_isla_sinonimos", "ambientes_extra.isla.sinonimos", "paso2", "Isla: palabras con las que se reconoce", LISTA, _ARCHIVO["ambientes_extra"]["isla"]["sinonimos"],
          "Palabras separadas por coma. Una pieza o un sector que las dice se cuenta como «isla»."),
    Campo("amb_isla_servicios", "ambientes_extra.isla.servicios", "paso2", "Isla: qué se pregunta", LISTA, _ARCHIVO["ambientes_extra"]["isla"]["servicios"],
          "Se pregunta por cada isla: pileta, zocalo y/o anafe.", permitidos=_SERVICIOS_AMBIENTE),
    Campo("localidad_por_defecto", "defaults.localidad_por_defecto", "operativos", "Localidad por defecto", TEXTO, "rosario",
          "Se completa sola en un pedido que no dice la localidad (se ve marcada «por defecto») y es la zona de flete de respaldo. Tiene que ser una de las localidades cargadas.", catalogo="zonas"),
    # ─── IVA y plazo: el campo guarda su ruta y además los DERIVADOS (ver más abajo) ─────────
    Campo("iva_percentage", "iva.percentage", "costing", "IVA (%)", PORCENTAJE, 21,
          "Se aplica a todos los catálogos (que vienen sin IVA). Al guardar se actualiza solo el multiplicador (1 + IVA/100).", 0, 50, 0.5),
    Campo("plazo_default_dias", "delivery_days.default", "operativos", "Plazo de entrega por defecto (días)", NUMERO, 30,
          "Desde la toma de medidas. Al guardar se actualiza solo el texto del plazo. Si el pedido escribe otro plazo, ese manda.", 1, 365, 1),
    Campo("plazo_por_m2", "delivery_days.range_enabled", "operativos", "Plazo según m² del pedido", SI_NO, False,
          "Activada: el plazo por defecto se reemplaza por el de los tramos de abajo."),
    Campo("plazo_tramo1_hasta_m2", "delivery_days.tiers.0.max_m2", "operativos", "Plazo por m²: primer tramo, hasta (m²)", METROS, 3,
          "Pedidos de hasta estos m² usan los días del primer tramo. Tiene que ser menor que el segundo.", 0.5, 500, 0.5),
    Campo("plazo_tramo1_dias", "delivery_days.tiers.0.days", "operativos", "Plazo por m²: primer tramo (días)", NUMERO, 20,
          "Se actualiza solo el texto del plazo.", 1, 365, 1),
    Campo("plazo_tramo2_hasta_m2", "delivery_days.tiers.1.max_m2", "operativos", "Plazo por m²: segundo tramo, hasta (m²)", METROS, 6,
          "Pedidos de más que el primer tramo y hasta estos m².", 0.5, 500, 0.5),
    Campo("plazo_tramo2_dias", "delivery_days.tiers.1.days", "operativos", "Plazo por m²: segundo tramo (días)", NUMERO, 30,
          "Se actualiza solo el texto del plazo.", 1, 365, 1),
    Campo("plazo_tramo3_dias", "delivery_days.tiers.2.days", "operativos", "Plazo por m²: pedidos más grandes (días)", NUMERO, 40,
          "Para lo que pasa del segundo tramo. Se actualiza solo el texto del plazo.", 1, 365, 1),
    Campo("flete_frases_sin_flete", "flete_frases.sin_flete", "operativos", "Frases que sacan el flete", LISTA, list(_FLETE_SIN),
          "Una frase por coma. Si el pedido la dice, el presupuesto va sin flete. Ej.: «sin flete», «sacar el flete»."),
    Campo("flete_frases_retira_cliente", "flete_frases.retira_cliente", "operativos", "Frases de «el cliente retira»", LISTA, list(_FLETE_RETIRA),
          "Sacan el flete solo si el pedido no pide flete en otra parte. Ej.: «lo retiro», «retira en fábrica». Un «retiro» de la mesada vieja no cuenta."),
    # ─── Paso 2: qué datos tiene que completar el operador antes de calcular ──────────────
    Campo("ctx_anafe_obligatorio", "contexto.campos.anafe.obligatorio", "paso2", "Anafe: obligatorio", SI_NO, True,
          "Activado: el Paso 2 no deja seguir sin decir si lleva anafe. Desactivado: queda como dato opcional."),
    Campo("ctx_pileta_obligatorio", "contexto.campos.pileta.obligatorio", "paso2", "Pileta: obligatoria", SI_NO, True,
          "Activado: el Paso 2 no deja seguir sin indicar la pileta (o que no lleva)."),
    Campo("ctx_zocalo_obligatorio", "contexto.campos.zocalo.obligatorio", "paso2", "Zócalo: obligatorio", SI_NO, True,
          "Activado: el Paso 2 no deja seguir sin indicar el zócalo (o que no lleva). Cliente, obra, material y localidad siempre son obligatorios."),
    Campo("ctx_por_ambiente_desde", "contexto.por_ambiente_desde", "paso2", "Preguntar por ambiente desde (ambientes)", NUMERO, 2,
          "Con esta cantidad de ambientes o más, pileta, zócalo y anafe se preguntan ambiente por ambiente.", 2, 10, 1),
    Campo("ctx_pileta_qty_max", "contexto.pileta_qty_max", "paso2", "Piletas por ambiente: máximo", NUMERO, 4,
          "Tope de piletas que se acepta en un mismo ambiente.", 1, 10, 1),
    Campo("ctx_zocalo_excluye_piezas", "contexto.zocalo_excluye_piezas", "paso2", "Piezas que no llevan zócalo", LISTA, ["isla", "pata"],
          "Palabras separadas por coma. Una pieza que las nombra se saltea al preguntar el zócalo."),
    Campo("ctx_borde_excluye_piezas", "contexto.borde_excluye_piezas", "paso2", "Piezas que no llevan borde", LISTA, ["pata", "patas"],
          "Palabras separadas por coma. Una pieza que las nombra («Pata de isla») se saltea al aplicar el borde: el frentín o regrueso va solo en la mesada."),
    Campo("ctx_parser_pares_no_pieza", "contexto.parser_pares_no_pieza", "paso2", "Palabras de un recorte (no una pieza)", LISTA,
          ["bacha", "pileta", "johnson", "anafe", "hornalla"],
          "Palabras separadas por coma. Una medida escrita justo después de ellas («bacha 52x37») no respalda una mesada al leer el texto."),
    Campo("ctx_parser_recorte_max_m", "contexto.parser_recorte_max_m", "paso2", "Recorte de bacha/anafe: lado máximo (m)", NUMERO, 0.9,
          "Una medida pegada a esas palabras solo se toma como recorte si ninguno de sus lados pasa este valor. Más grande es una mesada («mesada con bacha 2,40 x 0,60»).", 0.3, 2, 0.05),
    Campo("ctx_conectores_ambiente", "contexto_por_ambiente.conectores_ambiente", "paso2", "Separadores entre ambientes de un pedido corrido", LISTA,
          [",", ";", ".", "y", "e"],
          "Signos y palabras separadas por coma. En «cocina de 2 x 0,60 en granito y isla de 1 x 1 en mármol» cortan el pedido en un renglón por ambiente."),
    Campo("ctx_frases_mismo_material", "contexto_por_ambiente.frases_mismo_material", "paso2", "Frases de «mismo material»", LISTA,
          ["mismo material", "mismo color", "el mismo", "lo mismo", "igual", "idéntico", "idéntica", "identico", "identica"],
          "Palabras o frases separadas por coma. «Isla de 1 x 1 igual» usa el material del ambiente de arriba."),
    Campo("ctx_frases_referencia", "contexto_por_ambiente.frases_referencia", "paso2", "Frases de «mismo material que X»", LISTA,
          ["mismo material", "mismo color", "lo mismo", "igual", "idéntico", "idéntica", "identico", "identica"],
          "Palabras o frases separadas por coma. «Isla en mismo material que la cocina»: el renglón va con el ambiente que nombra."),
    Campo("ctx_conectores_finales_material", "contexto_por_ambiente.conectores_finales_material", "paso2", "Palabras que no terminan un material", LISTA,
          ["y", "e", "o", "en", "de", "con"],
          "Palabras separadas por coma. «granito negro boreal y» se lee como «granito negro boreal»."),
    Campo("ctx_bloqueo_activo", "contexto.bloqueo_activo", "paso2", "Bloquear el chat si faltan datos", SI_NO, False,
          "Activado: el chat también rechaza confirmar el contexto si falta algún dato obligatorio. Desactivado: solo lo avisa el formulario."),
    Campo("emision_bloqueo_activo", "emision.bloqueo_por_errores_activo", "paso2", "Frenar la emisión si hay errores graves", SI_NO, True,
          "Activado: no se valida, genera ni envía un presupuesto con un error grave (m² que no cierran, totales inconsistentes, 1 ml por defecto, pieza sin medida, servicio confirmado sin cobrar, cálculo desactualizado); el borrador queda guardado. Desactivado: se puede emitir igual y el error solo queda en el registro. Apagalo solo si frena un presupuesto que está bien."),
    Campo("ctx_vista_por_ambientes", "contexto_por_ambiente.vista_por_ambientes", "paso2", "Pantalla del Paso 2 por ambiente", SI_NO, True,
          "Activado: todo pedido nuevo usa la pantalla con la lista de ambientes a la izquierda. Desactivado: los pedidos nuevos usan la pantalla de siempre. Los pedidos que ya existen siguen con la que tenían."),
    Campo("ctx_ambiente_por_defecto", "contexto_por_ambiente.ambiente_por_defecto", "paso2", "Ambiente cuando el pedido no dice ninguno", TEXTO, "cocina",
          "Clave de un ambiente de la lista (cocina, bano, lavadero, quincho, isla…). Un pedido que no nombra ningún ambiente se crea con este."),
    # ─── Códigos de mano de obra (labor.json): cuál se usa para cada servicio, común y sinterizado ───
    Campo("sku_pegadopileta", "labor_skus.pegadopileta.normal", "mano_de_obra", "Agujero y pegado de pileta (común)", TEXTO, _ARCHIVO["labor_skus"]["pegadopileta"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_pegadopileta_sint", "labor_skus.pegadopileta.sinterizado", "mano_de_obra", "Agujero y pegado de pileta (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["pegadopileta"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_pileta_apoyo", "labor_skus.pileta_apoyo.normal", "mano_de_obra", "Agujero de pileta de apoyo (común)", TEXTO, _ARCHIVO["labor_skus"]["pileta_apoyo"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_pileta_apoyo_sint", "labor_skus.pileta_apoyo.sinterizado", "mano_de_obra", "Agujero de pileta de apoyo (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["pileta_apoyo"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_pileta_integrada_recta", "labor_skus.pileta_integrada_recta.normal", "mano_de_obra", "Pileta integrada recta (común)", TEXTO, _ARCHIVO["labor_skus"]["pileta_integrada_recta"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_pileta_integrada_recta_sint", "labor_skus.pileta_integrada_recta.sinterizado", "mano_de_obra", "Pileta integrada recta (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["pileta_integrada_recta"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_pileta_integrada_a45", "labor_skus.pileta_integrada_a45.normal", "mano_de_obra", "Pileta integrada a 45 (común)", TEXTO, _ARCHIVO["labor_skus"]["pileta_integrada_a45"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_pileta_integrada_a45_sint", "labor_skus.pileta_integrada_a45.sinterizado", "mano_de_obra", "Pileta integrada a 45 (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["pileta_integrada_a45"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_pileta_integrada_desague_oculto", "labor_skus.pileta_integrada_desague_oculto.normal", "mano_de_obra", "Pileta integrada desagüe oculto (común)", TEXTO, _ARCHIVO["labor_skus"]["pileta_integrada_desague_oculto"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_pileta_integrada_desague_oculto_sint", "labor_skus.pileta_integrada_desague_oculto.sinterizado", "mano_de_obra", "Pileta integrada desagüe oculto (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["pileta_integrada_desague_oculto"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("pileta_integrada_variante", "pileta_integrada.variante_por_defecto", "mano_de_obra", "Pileta integrada: variante si no se nombra otra", TEXTO, "recta",
          "recta, a45 o desague_oculto. Es la que se cobra cuando ni el plano ni el operador dicen cuál.", permitidos=tuple(VARIANTES_INTEGRADA)),
    Campo("sku_anafe", "labor_skus.anafe.normal", "mano_de_obra", "Agujero de anafe (común)", TEXTO, _ARCHIVO["labor_skus"]["anafe"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_anafe_sint", "labor_skus.anafe.sinterizado", "mano_de_obra", "Agujero de anafe (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["anafe"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_colocacion", "labor_skus.colocacion.normal", "mano_de_obra", "Colocación (común)", TEXTO, _ARCHIVO["labor_skus"]["colocacion"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_colocacion_sint", "labor_skus.colocacion.sinterizado", "mano_de_obra", "Colocación (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["colocacion"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_faldon", "labor_skus.faldon.normal", "mano_de_obra", "Faldón / frentín (común)", TEXTO, _ARCHIVO["labor_skus"]["faldon"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_faldon_sint", "labor_skus.faldon.sinterizado", "mano_de_obra", "Faldón / frentín (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["faldon"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_corte45", "labor_skus.corte45.normal", "mano_de_obra", "Corte a 45° (común)", TEXTO, _ARCHIVO["labor_skus"]["corte45"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_corte45_sint", "labor_skus.corte45.sinterizado", "mano_de_obra", "Corte a 45° (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["corte45"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_tomas", "labor_skus.tomas.normal", "mano_de_obra", "Agujeros de tomas (común)", TEXTO, _ARCHIVO["labor_skus"]["tomas"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_tomas_sint", "labor_skus.tomas.sinterizado", "mano_de_obra", "Agujeros de tomas (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["tomas"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_pulido", "labor_skus.pulido.normal", "mano_de_obra", "Pulido de cantos (común)", TEXTO, _ARCHIVO["labor_skus"]["pulido"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_pulido_sint", "labor_skus.pulido.sinterizado", "mano_de_obra", "Pulido de cantos (sinterizado)", TEXTO, _ARCHIVO["labor_skus"]["pulido"]["sinterizado"],
          "El que se usa con Dekton, Neolith, Puraprima y Laminatto.", catalogo="labor"),
    Campo("sku_regrueso", "labor_skus.regrueso.normal", "mano_de_obra", "Regrueso", TEXTO, _ARCHIVO["labor_skus"]["regrueso"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    Campo("sku_buna", "labor_skus.buna.normal", "mano_de_obra", "Buña", TEXTO, _ARCHIVO["labor_skus"]["buna"]["normal"],
          "Código de labor.json. Tiene que existir en el catálogo de mano de obra.", catalogo="labor"),
    # ─── Avanzado: cómo trabaja la IA y las reglas nuevas del taller (se prenden primero en «sombra») ───
    Campo("ia_opus_planos", "ai_engine.use_opus_for_plans", "avanzado", "Leer los planos con el modelo más potente", SI_NO, True,
          "Activado: la lectura de planos de dibujo usa Opus (más preciso, más caro). Desactivado: usa el modelo de siempre."),
    Campo("ia_opus_despues_despiece", "ai_engine.use_opus_after_despiece", "avanzado", "Opus también con el despiece ya confirmado", SI_NO, True,
          "Activado: sigue usando Opus aunque el despiece ya esté confirmado. Desactivado: ahorra, las medidas ya llegan como texto."),
    Campo("ia_lectura_doble", "ai_engine.dual_read_enabled", "avanzado", "Lectura doble del plano", SI_NO, True,
          "Activado: el plano se lee dos veces y se comparan los resultados."),
    Campo("ia_multi_crop", "ai_engine.multi_crop_enabled", "avanzado", "Lectura por recortes", SI_NO, True,
          "Activado: además se lee cada mesada recortada del plano."),
    Campo("ia_rotar_planos", "ai_engine.rotate_plan_images", "avanzado", "Girar las imágenes de los planos", SI_NO, False,
          "Activado: prueba rotaciones de la imagen del plano antes de leerla."),
    Campo("ia_dpi_planos", "ai_engine.plan_rasterization_dpi", "avanzado", "Calidad de la imagen del plano (DPI)", NUMERO, 300,
          "Más alto lee mejor los números chicos pero tarda más y cuesta más.", 100, 400, 1),
    Campo("ia_max_paginas", "ai_engine.max_paginas_plano", "avanzado", "Páginas de un plano que se leen", NUMERO, 6,
          "Cada página se lee por separado: más páginas cuestan más.", 1, 20, 1),
    Campo("ia_max_ejemplos", "ai_engine.max_examples", "avanzado", "Ejemplos validados que se le muestran a la IA", NUMERO, 1,
          "Cuántos presupuestos de ejemplo se agregan al pedido (más ejemplos = más caro).", 0, 5, 1),
    Campo("ia_reglas_taller", "ai_engine.taller_rules_mode", "avanzado", "Reglas del taller para zócalos y alzadas", TEXTO, "off",
          "off = apagado (como siempre) · shadow = solo calcula y registra qué cambiaría · enforce = lo aplica. Se prende primero en shadow.",
          permitidos=_MODOS_FLAG),
    Campo("ia_negacion_operador", "ai_engine.operator_negation_mode", "avanzado", "Respetar «sin pileta» que escribe el operador", TEXTO, "off",
          "off = apagado (como siempre) · shadow = solo registra · enforce = una pileta negada por el operador no se agrega sola.",
          permitidos=_MODOS_FLAG),
    # ─── Textos del PDF (salen al cliente) ────────────────────────────────────────────────
    Campo("empresa_nombre", "company.name", "pdf", "Empresa: nombre", TEXTO, _ARCHIVO["company"]["name"]),
    Campo("empresa_subtitulo", "company.subtitle", "pdf", "Empresa: subtítulo", TEXTO, _ARCHIVO["company"]["subtitle"]),
    Campo("empresa_direccion", "company.address", "pdf", "Empresa: dirección", TEXTO, _ARCHIVO["company"]["address"]),
    Campo("empresa_telefono", "company.phone", "pdf", "Empresa: teléfono", TEXTO, _ARCHIVO["company"]["phone"]),
    Campo("empresa_email", "company.email", "pdf", "Empresa: email", TEXTO, _ARCHIVO["company"]["email"]),
    Campo("condiciones_generales", "conditions.general", "pdf", "Condiciones generales", TEXTO_LARGO, _ARCHIVO["conditions"]["general"],
          "Sale al pie del presupuesto. Una condición por línea (empezá cada una con *)."),
    Campo("condiciones_pago", "conditions.payment", "pdf", "Formas de pago", TEXTO_LARGO, _ARCHIVO["conditions"]["payment"],
          "Sale al pie del presupuesto. Una condición por línea."),
    Campo("edificio_cond_titulo", "condiciones_edificio.title", "pdf", "Condiciones de edificio: título", TEXTO,
          _ARCHIVO["condiciones_edificio"]["title"]),
    Campo("edificio_cond_encabezado", "condiciones_edificio.header_line", "pdf", "Condiciones de edificio: encabezado", TEXTO,
          _ARCHIVO["condiciones_edificio"]["header_line"], "Podés usar {cliente}, {obra} y {fecha}.",
          variables=("cliente", "obra", "fecha", "plazo")),
    Campo("edificio_cond_items", "condiciones_edificio.items", "pdf", "Condiciones de edificio: ítems", LINEAS,
          _ARCHIVO["condiciones_edificio"]["items"], "Un ítem por línea. Podés usar {cliente}, {obra}, {fecha} y {plazo}.",
          variables=("cliente", "obra", "fecha", "plazo")),
    Campo("edificio_cond_plazo", "condiciones_edificio.default_plazo", "pdf", "Condiciones de edificio: plazo por defecto", TEXTO,
          _ARCHIVO["condiciones_edificio"]["default_plazo"], "Es lo que reemplaza a {plazo} cuando el pedido no escribe uno."),
    Campo("edificio_divisor_mano_de_obra", "building.divisor_mano_de_obra", "edificios", "Edificio: divisor de mano de obra", NUMERO, 1.05,
          "La mano de obra de edificios (menos el flete) se divide por este número. 1 = sin descuento.", 1, 1.5, 0.01),
    # ─── Avisos de medidas raras (vigía): solo avisan en pantalla, no bloquean nada ───
    Campo("vigia_activo", "vigia.activo", "vigia", "Avisar medidas raras", SI_NO, True,
          "Activado: el sistema avisa en pantalla cuando una medida o un precio parece raro. Nunca bloquea nada."),
    Campo("vigia_cocina_m2_min", "vigia.ambientes.cocina.m2_min", "vigia", "Cocina: m² mínimos", NUMERO, _VIG["ambientes"]["cocina"]["m2_min"],
          "Avisa si la cocina suma menos m² que esto.", 0, 100, 0.1),
    Campo("vigia_cocina_m2_max", "vigia.ambientes.cocina.m2_max", "vigia", "Cocina: m² máximos", NUMERO, _VIG["ambientes"]["cocina"]["m2_max"],
          "Avisa si la cocina suma más m² que esto.", 0, 100, 0.1),
    Campo("vigia_cocina_largo_max", "vigia.ambientes.cocina.largo_max", "vigia", "Cocina: largo máximo de una pieza (m)", METROS, _VIG["ambientes"]["cocina"]["largo_max"],
          "Avisa si una pieza de la cocina es más larga que esto.", 0.1, 20, 0.05),
    Campo("vigia_bano_m2_min", "vigia.ambientes.bano.m2_min", "vigia", "Baño: m² mínimos", NUMERO, _VIG["ambientes"]["bano"]["m2_min"],
          "Avisa si el baño suma menos m² que esto.", 0, 100, 0.1),
    Campo("vigia_bano_m2_max", "vigia.ambientes.bano.m2_max", "vigia", "Baño: m² máximos", NUMERO, _VIG["ambientes"]["bano"]["m2_max"],
          "Avisa si el baño suma más m² que esto.", 0, 100, 0.1),
    Campo("vigia_bano_largo_max", "vigia.ambientes.bano.largo_max", "vigia", "Baño: largo máximo de una pieza (m)", METROS, _VIG["ambientes"]["bano"]["largo_max"],
          "Avisa si una pieza de el baño es más larga que esto.", 0.1, 20, 0.05),
    Campo("vigia_lavadero_m2_min", "vigia.ambientes.lavadero.m2_min", "vigia", "Lavadero: m² mínimos", NUMERO, _VIG["ambientes"]["lavadero"]["m2_min"],
          "Avisa si el lavadero suma menos m² que esto.", 0, 100, 0.1),
    Campo("vigia_lavadero_m2_max", "vigia.ambientes.lavadero.m2_max", "vigia", "Lavadero: m² máximos", NUMERO, _VIG["ambientes"]["lavadero"]["m2_max"],
          "Avisa si el lavadero suma más m² que esto.", 0, 100, 0.1),
    Campo("vigia_lavadero_largo_max", "vigia.ambientes.lavadero.largo_max", "vigia", "Lavadero: largo máximo de una pieza (m)", METROS, _VIG["ambientes"]["lavadero"]["largo_max"],
          "Avisa si una pieza de el lavadero es más larga que esto.", 0.1, 20, 0.05),
    Campo("vigia_quincho_m2_min", "vigia.ambientes.quincho.m2_min", "vigia", "Quincho: m² mínimos", NUMERO, _VIG["ambientes"]["quincho"]["m2_min"],
          "Avisa si el quincho suma menos m² que esto.", 0, 100, 0.1),
    Campo("vigia_quincho_m2_max", "vigia.ambientes.quincho.m2_max", "vigia", "Quincho: m² máximos", NUMERO, _VIG["ambientes"]["quincho"]["m2_max"],
          "Avisa si el quincho suma más m² que esto.", 0, 100, 0.1),
    Campo("vigia_quincho_largo_max", "vigia.ambientes.quincho.largo_max", "vigia", "Quincho: largo máximo de una pieza (m)", METROS, _VIG["ambientes"]["quincho"]["largo_max"],
          "Avisa si una pieza de el quincho es más larga que esto.", 0.1, 20, 0.05),
    Campo("vigia_isla_m2_min", "vigia.ambientes.isla.m2_min", "vigia", "Isla: m² mínimos", NUMERO, _VIG["ambientes"]["isla"]["m2_min"],
          "Avisa si la isla suma menos m² que esto.", 0, 100, 0.1),
    Campo("vigia_isla_m2_max", "vigia.ambientes.isla.m2_max", "vigia", "Isla: m² máximos", NUMERO, _VIG["ambientes"]["isla"]["m2_max"],
          "Avisa si la isla suma más m² que esto.", 0, 100, 0.1),
    Campo("vigia_isla_largo_max", "vigia.ambientes.isla.largo_max", "vigia", "Isla: largo máximo de una pieza (m)", METROS, _VIG["ambientes"]["isla"]["largo_max"],
          "Avisa si una pieza de la isla es más larga que esto.", 0.1, 20, 0.05),
    Campo("vigia_prof_min", "vigia.profundidad_min", "vigia", "Profundidad mínima (m)", METROS, _VIG["profundidad_min"],
          "Avisa si una pieza tiene menos profundidad que esto.", 0, 5, 0.05),
    Campo("vigia_prof_max", "vigia.profundidad_max", "vigia", "Profundidad máxima (m)", METROS, _VIG["profundidad_max"],
          "Avisa si una pieza tiene más profundidad que esto.", 0, 5, 0.05),
    Campo("vigia_sin_control_prof", "vigia.sin_control_profundidad", "vigia", "Piezas sin control de profundidad", LISTA,
          _VIG["sin_control_profundidad"], "Palabras separadas por coma. A estas piezas (alzadas, zócalos, patas…) no se les controla la profundidad."),
    Campo("vigia_placa_largo", "vigia.placa_natural_largo", "vigia", "Placa de piedra natural: largo (m)", METROS, _VIG["placa_natural_largo"],
          "Avisa si una pieza no entra en la placa. Medida provisoria: confirmala con el proveedor.", 0.5, 10, 0.05),
    Campo("vigia_placa_ancho", "vigia.placa_natural_ancho", "vigia", "Placa de piedra natural: ancho (m)", METROS, _VIG["placa_natural_ancho"],
          "Avisa si una pieza no entra en la placa. Medida provisoria: confirmala con el proveedor.", 0.5, 10, 0.05),
    Campo("vigia_tolerancia_precio", "vigia.tolerancia_precio_pct", "vigia", "Precio contra el catálogo: diferencia permitida (%)", PORCENTAJE, _VIG["tolerancia_precio_pct"],
          "Avisa si un precio se aleja del catálogo más que este porcentaje.", 0, 100, 1),
    Campo("vigia_tolerancia_m2", "vigia.tolerancia_m2_pct", "vigia", "M² contra el plano: diferencia permitida (%)", PORCENTAJE, _VIG["tolerancia_m2_pct"],
          "Si el plano imprime sus m² y el despiece suma menos por más que esto, pide confirmación antes de emitir.", 0, 100, 0.5),
    # ─── Datos de la IA: cada presupuesto verificado se guarda como «caso» (datos + planos) ───
    Campo("datos_ia_min_libre_mb", "datos_ia.min_libre_mb", "datos_ia", "Espacio libre mínimo para guardar planos (MB)", NUMERO,
          _ARCHIVO["datos_ia"]["min_libre_mb"],
          "Si el disco tiene menos espacio libre que esto, el caso se guarda sin copiar el plano (los datos sí se guardan).", 0, 100000, 50),
    # ─── ¿Conviene un modelo propio? Umbrales del semáforo de la pestaña «Datos de la IA» ───
    Campo("modelo_propio_casos_minimos", "modelo_propio.casos_minimos", "modelo_propio", "Casos verificados que hacen falta", NUMERO,
          _MP["casos_minimos"], "Con menos presupuestos verificados que esto, todavía no alcanza para probar un modelo propio.", 1, 100000, 1),
    Campo("modelo_propio_meses_estancado", "modelo_propio.meses_estancado", "modelo_propio", "Meses para decir «dejó de mejorar»", NUMERO,
          _MP["meses_estancado"], "Cuántos meses seguidos se miran para ver si la IA sigue mejorando.", 2, 24, 1),
    Campo("modelo_propio_mejora_minima_pp", "modelo_propio.mejora_minima_pp", "modelo_propio", "Mejora mínima (puntos de %)", NUMERO,
          _MP["mejora_minima_pp"], "Si el % de piezas corregidas bajó menos que esto en esos meses, se considera que la IA dejó de mejorar.", 0, 100, 0.5),
    Campo("modelo_propio_casos_min_por_mes", "modelo_propio.casos_min_por_mes", "modelo_propio", "Casos por mes para que el mes cuente", NUMERO,
          _MP["casos_min_por_mes"], "Un mes con menos presupuestos verificados que esto no se usa para decir si la IA mejora.", 1, 10000, 1),
    Campo("modelo_propio_costo_hosting", "modelo_propio.costo_hosting_mensual_usd", "modelo_propio", "Costo mensual de tener un modelo propio (USD)", NUMERO,
          _MP["costo_hosting_mensual_usd"], "Lo que costaría por mes tener el modelo funcionando. Valor provisorio: confirmalo.", 0, 1000000, 10),
    Campo("modelo_propio_factor_costo", "modelo_propio.factor_costo", "modelo_propio", "Cuántas veces más tiene que costar leer planos", NUMERO,
          _MP["factor_costo"], "Si leer planos con la IA cuesta esta cantidad de veces el costo del modelo propio (2 meses seguidos), conviene cambiar.", 0.1, 100, 0.1),
)

# Claves que se calculan solas a partir de un campo, para que nunca queden desparejas:
# {ruta del campo: [(ruta derivada, función del valor ya validado)]}
DERIVADOS: dict[str, list] = {
    "iva.percentage": [("iva.multiplier", lambda p: round(1 + float(p) / 100, 4))],
    **{f"delivery_days.tiers.{i}.days": [(f"delivery_days.tiers.{i}.display", lambda d: f"{int(d)} dias desde la toma de medidas")]
       for i in range(3)},
    "delivery_days.default": [
        ("delivery_days.display", lambda d: f"{int(d)} dias desde la toma de medidas"),
    ],
}

POR_RUTA = {c.ruta: c for c in CAMPOS}
POR_ID = {c.id: c for c in CAMPOS}


def rutas_en_pantalla() -> frozenset[str]:
    """Rutas de config.json que la pantalla de producción deja editar (los campos no ocultos)."""
    rutas = {c.ruta for c in CAMPOS if not c.oculto}
    for ruta in list(rutas):
        rutas.update(d for d, _ in DERIVADOS.get(ruta, []))
    return frozenset(rutas)


def _chequear_variables(campo: Campo, texto: str) -> None:
    """Un texto con {variables} solo puede usar las permitidas y con llaves bien cerradas."""
    if campo.variables is None:
        return
    try:
        usadas = {n for _, n, _, _ in string.Formatter().parse(texto) if n is not None}
    except ValueError:
        raise ValueError("las llaves { } no están bien cerradas") from None
    if any(not n.isidentifier() for n in usadas) or usadas - set(campo.variables):
        raise ValueError("solo se pueden usar " + ", ".join("{" + v + "}" for v in campo.variables))


def validar(campo: Campo, valor: object) -> object:
    """Devuelve el valor limpio o levanta ValueError con un mensaje para el operador."""
    if campo.tipo == SI_NO:
        if not isinstance(valor, bool):
            raise ValueError("tiene que ser sí o no")
        return valor
    if campo.tipo == TEXTO:
        if not isinstance(valor, str) or not valor.strip():
            raise ValueError("no puede estar vacío")
        if len(valor) > 200:
            raise ValueError("es demasiado largo (máx. 200 caracteres)")
        _chequear_variables(campo, valor)
        if campo.permitidos is not None and valor.strip() not in campo.permitidos:
            raise ValueError("solo se puede usar: " + ", ".join(campo.permitidos))
        return valor.strip()
    if campo.tipo == TEXTO_LARGO:
        if not isinstance(valor, str) or not valor.strip():
            raise ValueError("no puede estar vacío")
        if len(valor) > 3000:
            raise ValueError("es demasiado largo (máx. 3000 caracteres)")
        return "\n".join(l.rstrip() for l in valor.strip().splitlines())
    if campo.tipo == LINEAS:
        if not isinstance(valor, list) or not all(isinstance(x, str) for x in valor):
            raise ValueError("tiene que ser una lista de textos")
        limpias = [x.strip() for x in valor if x.strip()]
        if not limpias:
            raise ValueError("tiene que tener al menos un ítem")
        if len(limpias) > 30 or any(len(x) > 600 for x in limpias):
            raise ValueError("demasiados ítems o alguno es demasiado largo (máx. 600 caracteres)")
        for x in limpias:
            _chequear_variables(campo, x)
        return limpias
    if campo.tipo == LISTA:
        if not isinstance(valor, list) or not all(isinstance(x, str) for x in valor):
            raise ValueError("tiene que ser una lista de palabras")
        limpia: list[str] = []
        for x in valor:
            p = x.strip().lower()
            if p and p not in limpia:
                limpia.append(p)
        if not limpia:
            raise ValueError("tiene que tener al menos una palabra")
        if len(limpia) > 30 or any(len(p) > 40 for p in limpia):
            raise ValueError("demasiadas palabras o alguna es demasiado larga")
        if campo.permitidos is not None and any(p not in campo.permitidos for p in limpia):
            raise ValueError("solo se puede usar: " + ", ".join(campo.permitidos))
        return limpia
    # numéricos
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor or valor in (float("inf"), float("-inf")):
        raise ValueError("tiene que ser un número")
    if campo.minimo is not None and valor < campo.minimo:
        raise ValueError(f"no puede ser menor que {campo.minimo:g}")
    if campo.maximo is not None and valor > campo.maximo:
        raise ValueError(f"no puede ser mayor que {campo.maximo:g}")
    if campo.paso == 1 and isinstance(campo.defecto, int) and valor != int(valor):
        raise ValueError("tiene que ser un número entero")   # días, mesadas por viaje: no tienen decimales
    return int(valor) if campo.paso == 1 and isinstance(campo.defecto, int) else valor
