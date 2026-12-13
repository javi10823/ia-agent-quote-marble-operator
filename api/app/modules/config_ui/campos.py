"""Esquema declarativo de los campos de Configuración que el operador puede editar.

Una sola lista (CAMPOS) dice qué se edita, dónde vive en config.json, cómo se valida y cómo se
llama en pantalla. Agregar un campo nuevo es agregar una línea acá: el endpoint, la validación y
la etiqueta «editable en pantalla» de Reglas de negocio salen de esta lista.

`id` conserva la clave plana que ya usaba la pantalla (ConfigEditableFields), para no romper nada.
"""
from __future__ import annotations

from dataclasses import dataclass

# Tipos de campo
METROS = "metros"
NUMERO = "numero"
PORCENTAJE = "porcentaje"
TEXTO = "texto"
SI_NO = "si_no"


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


SECCIONES: tuple[Seccion, ...] = (
    Seccion("mesada", "Defaults de mesada", True),
    Seccion("operativos", "Defaults operativos", True),
    Seccion("descuentos", "Descuentos", False),
    Seccion("costing", "Costing", False),
    Seccion("edificios", "Edificios", False),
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
    Campo("edificio_flete_mesadas_per_trip", "building.flete_mesadas_per_trip", "edificios", "Edificio: mesadas por viaje de flete", NUMERO, 6,
          "En obras de edificio se cobra un flete cada tantas piezas (redondeando para arriba).", 1, 50, 1),
    Campo("edificio_divisor_mano_de_obra", "building.divisor_mano_de_obra", "edificios", "Edificio: divisor de mano de obra", NUMERO, 1.05,
          "La mano de obra de edificios (menos el flete) se divide por este número. 1 = sin descuento.", 1, 1.5, 0.01),
)

POR_RUTA = {c.ruta: c for c in CAMPOS}
POR_ID = {c.id: c for c in CAMPOS}


def rutas_en_pantalla() -> frozenset[str]:
    """Rutas de config.json que la pantalla de producción deja editar (los campos no ocultos)."""
    return frozenset(c.ruta for c in CAMPOS if not c.oculto)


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
        return valor.strip()
    # numéricos
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor or valor in (float("inf"), float("-inf")):
        raise ValueError("tiene que ser un número")
    if campo.minimo is not None and valor < campo.minimo:
        raise ValueError(f"no puede ser menor que {campo.minimo:g}")
    if campo.maximo is not None and valor > campo.maximo:
        raise ValueError(f"no puede ser mayor que {campo.maximo:g}")
    return valor
