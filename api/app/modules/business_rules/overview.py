"""Reglas de negocio en lenguaje de operador, para mostrarlas en Configuración (solo lectura).

Las reglas que ya no viven en la cabeza de una persona sino en el sistema: cuáles son los valores
vigentes y qué hace el código en cada paso. Los números se leen EN VIVO de `catalog/config.json`
(`company_config`), así lo que se muestra no puede quedar desactualizado respecto de lo que se calcula.
Cada regla indica si se edita en pantalla (`pantalla`), si vive en config.json pero la pantalla todavía no
la muestra (`archivo`) o si está fija en el código (`fijo`).

Si se cambia una regla en el calculador o en las guardas del agente, hay que cambiarla también acá
(hay un test que obliga a que cada sección tenga reglas y a que los valores salgan de la config).
"""
from __future__ import annotations

from typing import Any

from app.core import company_config
from app.modules.config_ui.campos import rutas_en_pantalla

PANTALLA = "pantalla"  # se edita desde Configuración (pestaña «Defaults operativos»)
ARCHIVO = "archivo"    # vive en config.json pero la pantalla todavía no lo muestra: se cambia pidiéndolo
FIJO = "fijo"          # regla escrita en el código: se cambia con una modificación del sistema

# Rutas de config.json que la pantalla de Configuración deja editar: salen del esquema declarativo
# (config_ui/campos.py), así que al agregar un campo allá la etiqueta de acá cambia sola.
EN_PANTALLA = rutas_en_pantalla()


def _num(value: Any) -> str:
    """12 → «12», 1.5 → «1,5» (formato argentino)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(v)) if v == int(v) else str(v).replace(".", ",")


def _cm(metros: Any) -> str:
    try:
        return _num(round(float(metros) * 100, 1)) + " cm"
    except (TypeError, ValueError):
        return str(metros)


def _pct(fraccion: float) -> str:
    """0.5 → «50»."""
    return _num(round(float(fraccion) * 100, 1))


def _lista(items: Any) -> str:
    return ", ".join(str(i).capitalize() for i in (items or [])) or "—"


def _r(text: str, claves: tuple[str, ...] = ()) -> dict:
    """Una regla. Sin `claves` es una regla fija del código; con `claves` (rutas de config.json) es
    «pantalla» si TODAS se editan desde Configuración y «archivo» si alguna solo está en el JSON."""
    if not claves:
        return {"text": text, "kind": FIJO, "claves": []}
    kind = PANTALLA if all(c in EN_PANTALLA for c in claves) else ARCHIVO
    return {"text": text, "kind": kind, "claves": list(claves)}


_RUTAS_SKU = tuple(f"labor_skus.{k}.{v}" for k, v in (
    ("pegadopileta", "normal"), ("pegadopileta", "sinterizado"), ("pileta_apoyo", "normal"), ("pileta_apoyo", "sinterizado"),
    *((f"pileta_integrada_{v}", k) for v in ("recta", "a45", "desague_oculto") for k in ("normal", "sinterizado")),
    ("anafe", "normal"), ("anafe", "sinterizado"), ("colocacion", "normal"), ("colocacion", "sinterizado"),
    ("faldon", "normal"), ("faldon", "sinterizado"), ("corte45", "normal"), ("corte45", "sinterizado"),
    ("tomas", "normal"), ("tomas", "sinterizado"), ("pulido", "normal"), ("pulido", "sinterizado"),
    ("regrueso", "normal"), ("buna", "normal")))


def build_overview() -> dict:
    g = company_config.get
    iva = g("iva.multiplier", 1.21)
    iva_pct = g("iva.percentage", 21)
    zonas = g("zone_aliases", {}) or {}
    zonas_cercanas = sorted(z for z, v in zonas.items() if isinstance(v, dict) and not v.get("pulido_extra"))
    tiers = g("delivery_days.tiers", []) or []
    plate = g("plate_sizes", {}) or {}
    est, esp = plate.get("estandar", {}), plate.get("especial", {})

    sections = [
        {
            "id": "quien-hace-que",
            "title": "Quién hace qué",
            "intro": "La IA lee y propone; el código calcula y valida; vos confirmás cada paso.",
            "rules": [
                _r("Valentina (la IA) interpreta el pedido: separa los materiales, extrae cliente, localidad, plazo, "
                   "obra y servicios, y propone el despiece. No decide ningún precio ni total."),
                _r("Cómo trabaja la IA con los planos (modelo, lectura doble, calidad de imagen, ejemplos) y las reglas nuevas del "
                   "taller («apagado», «sombra» o «aplicar») se eligen en la sección Avanzado de Configuración.",
                   ("ai_engine.use_opus_for_plans", "ai_engine.use_opus_after_despiece", "ai_engine.dual_read_enabled",
                    "ai_engine.multi_crop_enabled", "ai_engine.rotate_plan_images", "ai_engine.plan_rasterization_dpi",
                    "ai_engine.max_examples", "ai_engine.taller_rules_mode", "ai_engine.operator_negation_mode")),
                _r("El cálculo (material, mano de obra, piletas, flete, descuentos, totales) lo hace código determinístico: "
                   "con los mismos datos da siempre el mismo resultado."),
                _r("Nada se calcula sin que confirmes el contexto y el despiece. Si editás una pieza o un dato que "
                   "cambia el cálculo, el cálculo se descarta y hay que confirmar de nuevo."),
                _r("Datos que el Paso 2 pide antes de seguir: cliente, obra, material y localidad siempre; anafe, pileta y zócalo "
                   "solo si están marcados como obligatorios. Con " + str(g("contexto.por_ambiente_desde", 2)) + " ambientes o más, "
                   "pileta, zócalo y anafe se preguntan ambiente por ambiente. Cada ambiente (cocina, isla, baño, lavadero, quincho) "
                   "se reconoce por sus palabras y lleva sus propias preguntas; ambas listas se editan en pantalla.",
                   ("contexto.campos.anafe.obligatorio", "contexto.campos.pileta.obligatorio", "contexto.campos.zocalo.obligatorio",
                    "contexto.por_ambiente_desde", *(f"{r}.{k}" for r in ("contexto.ambientes.cocina", "contexto.ambientes.bano", "contexto.ambientes.lavadero", "contexto.ambientes.quincho", "ambientes_extra.isla") for k in ("sinonimos", "servicios")), "contexto.pileta_qty_max", "contexto.zocalo_excluye_piezas", "contexto.bloqueo_activo")),
                _r("Antes de generar el PDF y el Excel el sistema valida el cálculo (que los m² cierren con las piezas, "
                   "que los totales sumen). Con errores no genera."),
            ],
        },
        {
            "id": "precios-y-redondeo",
            "title": "Precios, IVA y redondeo",
            "rules": [
                _r(f"IVA: {_num(iva_pct)} % (multiplicador {_num(iva)}). Los precios de los PDF incluyen IVA.", ("iva.multiplier", "iva.percentage")),
                _r(f"Material en dólares: precio unitario = lista × {_num(iva)} redondeado hacia abajo; "
                   "total del material = m² × ese unitario, redondeado al entero."),
                _r(f"Mano de obra y flete en pesos: base × {_num(iva)}, redondeado al entero."),
                _r("Los m² de cada pieza no se redondean; el total de m² se redondea a 2 decimales."),
                _r("Total en pesos = mano de obra + piletas + flete (y el material si es nacional en pesos). "
                   "Total en dólares = material importado. Se muestran separados."),
            ],
        },
        {
            "id": "piezas-y-medidas",
            "title": "Piezas y medidas",
            "rules": [
                _r("Mesada, zócalo, alzada y faldón son piezas separadas en el despiece; cada zócalo va en su línea, "
                   "no se suman los metros de varios en una sola."),
                _r(f"Si el pedido no dice la profundidad: {_cm(g('measurements.default_depth', 0.6))}. "
                   f"Alto de zócalo por defecto: {_cm(g('measurements.default_zocalo_height', 0.05))}; "
                   f"alto de alzada por defecto: {_cm(g('measurements.default_alzada_height', 0.6))}.",
                   ("measurements.default_depth", "measurements.default_zocalo_height", "measurements.default_alzada_height")),
                _r(f"Patas de isla: si no se pregunta el alto, se asume {_cm(g('measurements.default_pata_height', 0.9))}.",
                   ("measurements.default_pata_height",)),
                _r("Formas no rectangulares se miden por el rectángulo que las envuelve (largo máximo × ancho máximo)."),
                _r("Los agujeros (pileta, anafe, tomas) no descuentan m² de material."),
                _r("Un faldón con medidas (largo × alto) suma sus m² al material y además cobra su mano de obra."),
                _r("Un pedido con varios materiales genera un presupuesto por material, de la misma obra y el mismo cliente."),
                _r("Avisos de medidas raras (todavía sin usar en pantalla): " + ("prendidos" if company_config.vigia_activo() else "apagados")
                   + ". Solo avisan, nunca bloquean.", ("vigia.activo",)),
                _r("Aviso por m² de cada ambiente: " + "; ".join(
                       f"{k} entre {_num(r[0])} y {_num(r[1])} m² (pieza hasta {_num(r[2])} m)"
                       for k in ("cocina", "bano", "lavadero", "quincho", "isla") if (r := company_config.rango_ambiente(k)))
                   + ".", tuple(f"vigia.ambientes.{k}.{c}" for k in ("cocina", "bano", "lavadero", "quincho", "isla")
                                for c in ("m2_min", "m2_max", "largo_max"))),
                _r(f"Aviso de profundidad: fuera de {_cm(company_config.prof_rango()[0])} a {_cm(company_config.prof_rango()[1])}. "
                   "No se controla en " + ", ".join(company_config.palabras_sin_control_profundidad()) + ".",
                   ("vigia.profundidad_min", "vigia.profundidad_max", "vigia.sin_control_profundidad")),
                _r(f"Aviso de placa de piedra natural: {_num(company_config.placa_natural()[0])} × {_num(company_config.placa_natural()[1])} m "
                   "(provisorio); y de precio: más de "
                   f"{_num(company_config.tolerancia_precio_pct())} % de diferencia con el catálogo.",
                   ("vigia.placa_natural_largo", "vigia.placa_natural_ancho", "vigia.tolerancia_precio_pct")),
            ],
        },
        {
            "id": "merma",
            "title": "Merma y sobrante",
            "rules": [
                _r(f"Solo los materiales sintéticos tienen merma: {_lista(g('materials.sinteticos'))}. "
                   "La piedra natural (granito, mármol) nunca; el Granito Negro Brasil jamás, sin excepción.", ("materials.sinteticos",)),
                _r(f"Se compara con media placa en: {_lista(g('materials.merma_media_placa'))}; "
                   f"con placa entera en: {_lista(g('materials.merma_placa_entera'))}.",
                   ("materials.merma_media_placa", "materials.merma_placa_entera")),
                _r(f"Placa estándar de {_num(est.get('m2'))} m²; placa especial de {_num(esp.get('m2'))} m².",
                   ("plate_sizes.estandar.m2", "plate_sizes.especial.m2")),
                _r(f"Desperdicio = m² de referencia − m² necesarios. Si es menor que {_num(g('merma.small_piece_threshold_m2', 1.0))} m² "
                   "no hay sobrante: se cobran los m² exactos.", ("merma.small_piece_threshold_m2",)),
                _r(f"Si el desperdicio es igual o mayor a ese umbral, se agrega una línea SOBRANTE por el {_pct(company_config.fraccion_sobrante())} % "
                   "del desperdicio, al mismo precio del material.", ("merma.fraccion_sobrante",)),
                _r("Si el material está en stock (y la pieza alcanza) no se aplica merma."),
            ],
        },
        {
            "id": "descuentos",
            "title": "Descuentos",
            "intro": "Se aplica uno solo, en este orden de prioridad. Siempre sobre el material: nunca sobre la mano de obra ni el flete.",
            "rules": [
                _r("1) El descuento que dice el pedido (por ejemplo «descuento 5 % arquitecta») manda sobre todos."),
                _r(f"2) Cliente que figura en la lista de arquitectos: {_num(g('discount.imported_percentage', 5))} % si el "
                   f"material es importado (dólares), {_num(g('discount.national_percentage', 8))} % si es nacional (pesos).",
                   ("discount.imported_percentage", "discount.national_percentage")),
                _r(f"3) Obra de edificio con más de {_num(g('discount.building_min_m2_threshold', 15))} m² en total "
                   f"(sumando todos los materiales): {_num(g('discount.building_percentage', 18))} %.",
                   ("discount.building_min_m2_threshold", "discount.building_percentage")),
                _r(f"4) Cliente común con más de {_num(g('discount.min_m2_threshold', 6))} m²: "
                   f"{_num(g('discount.imported_percentage', 5))} % importado, {_num(g('discount.national_percentage', 8))} % nacional.",
                   ("discount.min_m2_threshold", "discount.imported_percentage", "discount.national_percentage")),
            ],
        },
        {
            "id": "mano-de-obra",
            "title": "Mano de obra y servicios",
            "rules": [
                _r(f"Colocación: se cobra sobre el total de m² (con zócalos), con un mínimo de {_num(g('colocacion.min_quantity', 1.0))} m².",
                   ("colocacion.min_quantity",)),
                _r("En obras de edificio no se cobra colocación."),
                _r("Cada servicio de mano de obra (pegado de pileta, apoyo, anafe, colocación, faldón, corte a 45°, tomas, pulido, "
                   "regrueso, buña) cobra el código de labor.json que figura en Configuración; con Dekton, Neolith, Puraprima o "
                   "Laminatto se usa el código «sinterizado».",
                   tuple(r for r in _RUTAS_SKU)),
                _r("Pileta empotrada o bajo mesada: producto Johnson (si se compra en D'Angelo) + «agujero y pegado». "
                   "Pileta de apoyo: solo «agujero de apoyo» (no se cobra pegado ni producto)."),
                _r("Pileta integrada: la arma el taller y se cobra su código propio (no «agujero y pegado»). Si ni el plano ni el "
                   f"operador dicen cuál, va la variante «{g('pileta_integrada.variante_por_defecto', 'recta')}».",
                   ("pileta_integrada.variante_por_defecto",)),
                _r("Pileta que trae el cliente: " + ("se cobra el agujero." if g("defaults.sin_pileta_cobra_agujero", True)
                                                     else "no se cobra el agujero."), ("defaults.sin_pileta_cobra_agujero",)),
                _r("Anafe: solo si el pedido o el plano lo mencionan; una cocina no lleva anafe automático. Tomas de corriente: por unidad."),
                _r("Regrueso (granito, mármol, Silestone, Purastone): mano de obra «regrueso» por metro lineal, y si el despiece "
                   f"no trae piezas de regrueso se suman {_cm(company_config.regrueso_alto_m())} × los metros al material.",
                   ("measurements.regrueso_alto_m",)),
                _r("Faldón: «armado de frentín» por metro lineal + «corte a 45» por 2 veces los metros. "
                   "En materiales sinterizados (Dekton, Neolith, Laminatto, Puraprima) usan sus SKU propios."),
            ],
        },
        {
            "id": "flete-y-plazo",
            "title": "Flete y plazo de entrega",
            "rules": [
                _r(f"El flete depende de la localidad del pedido ({len(zonas)} localidades cargadas). "
                   f"Si no se indica, se usa la localidad por defecto ({g('defaults.localidad_por_defecto', 'rosario')}).",
                   ("zone_aliases", "defaults.localidad_por_defecto")),
                _r("En todas las localidades salvo " + ", ".join(z.title() for z in zonas_cercanas)
                   + ", si hay colocación se suma un pulido de cantos.", ("zone_aliases",)),
                _r(f"Ese pulido de cantos cuesta el {_pct(company_config.fraccion_pulido_extra())} % del flete.", ("flete.fraccion_pulido_extra",)),
                _r(f"Edificios: la mano de obra (menos el flete) se divide por {_num(company_config.divisor_mano_de_obra_edificio())}.",
                   ("building.divisor_mano_de_obra",)),
                _r(f"Las mesadas de {_num(company_config.dos_tramos_desde_m())} m o más (que no sean de edificio) llevan la leyenda "
                   "«SE REALIZA EN 2 TRAMOS».", ("measurements.dos_tramos_desde_m",)),
                _r(f"Un descuento escrito en el pedido solo se acepta entre {company_config.rango_descuento_operador()[0]} % y "
                   f"{company_config.rango_descuento_operador()[1]} %.", ("discount.operador_min_pct", "discount.operador_max_pct")),
                _r("En una obra con varios materiales el flete se cobra una sola vez, en el presupuesto principal; "
                   "los demás lo aclaran en una nota del PDF."),
                _r("Sin flete solo si el operador lo pide: «sin flete», «sacar el flete», o que el cliente retira en fábrica "
                   "(«lo retiro yo», «retira en fábrica»). Un «retiro» de la mesada vieja en obra no saca el flete. "
                   "Las frases se editan en pantalla.", ("flete_frases.sin_flete", "flete_frases.retira_cliente")),
                _r(f"Edificio: {_num(g('building.fletes_por_defecto', 4))} viajes de flete por defecto (el operador los edita).", ("building.fletes_por_defecto",)),
                _r(f"Plazo por defecto: {g('delivery_days.display', '30 días desde la toma de medidas')}. "
                   "Si el pedido escribe un plazo, ese manda.", ("delivery_days.display", "delivery_days.default")),
                _r("Plazo por tramos de m²: " + (", ".join(f"hasta {_num(t.get('max_m2'))} m² → {t.get('days')} días" for t in tiers if t.get("max_m2", 999) < 999)
                                                  + f", más → {tiers[-1].get('days')} días" if tiers else "sin tramos")
                   + (" (activo)." if g("delivery_days.range_enabled", False) else " (hoy desactivado: se usa el plazo por defecto)."),
                   ("delivery_days.range_enabled", "delivery_days.tiers.0.max_m2", "delivery_days.tiers.0.days", "delivery_days.tiers.1.max_m2", "delivery_days.tiers.1.days", "delivery_days.tiers.2.days")),
            ],
        },
        {
            "id": "documentos",
            "title": "PDF y Excel",
            "rules": [
                _r(f"Forma de pago del PDF: {g('defaults.forma_pago', 'Contado')} (CONTADO EFVO).", ("defaults.forma_pago",)),
                _r("Generar crea el PDF para el cliente y el Excel para el taller, con el mismo nombre, y los sube a Drive. "
                   "Si después editás algo que aparece en el PDF (cliente, obra, plazo, piezas, localidad…), el presupuesto vuelve a Borrador y hay que generarlo de nuevo."),
                _r("Las condiciones y formas de pago que lleva el PDF salen de la configuración de la empresa "
                   "(textos de «Condiciones» y «Formas de pago»).",
                   ("conditions.general", "conditions.payment", "company.name", "company.subtitle", "company.address",
                    "company.phone", "company.email")),
                _r("Los edificios llevan además un PDF de condiciones de contratación (título, encabezado, ítems y plazo por defecto).",
                   ("condiciones_edificio.title", "condiciones_edificio.header_line", "condiciones_edificio.items",
                    "condiciones_edificio.default_plazo")),
            ],
        },
    ]
    return {"version": "2026-12-13", "sections": sections}
