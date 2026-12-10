"""
Qué vistas y columnas de GOBS alimentan la caracterización de cada municipio.

Nombres reales verificados el 2026-12-10 en information_schema (solo metadatos y conteos
agregados; ver INVENTARIO_FUENTES_REPORTERIA.md). Cada municipio tiene su propia estructura:
no se asume que todos traen las mismas columnas. Una columna en None = no existe en ese municipio.

Solo se leen las columnas listadas aquí (nunca SELECT *): no se traen teléfonos, correos,
firmas, representantes legales ni anexos.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class FuenteCaracterizacion:
    schema: str
    nombre_municipio: str                    # como aparece en "Municipio" (notificación)
    rit: str | None
    rit_fecha: str = "Fecha de la visita"
    rit_tramite: str | None = "Elija tramite yo servicio"
    rit_ciiu: tuple = ("Codigo Actividad nueva", "Codigo Actividad CIIU")
    rit_fecha_inicio: str | None = None
    rit_fecha_cancelacion: str | None = None
    rit_barrio: str | None = None
    sedes: str | None = "uvw_cq_datos_del_establecimiento"
    sedes_nombre: str | None = None
    sedes_direccion: str | None = None
    sedes_barrio: str | None = None
    sedes_fecha_inicio: str | None = None
    sedes_fecha_cancelacion: str | None = None
    dyp: str | None = None                   # ICA anual (ingresos renglones 8 y 10)
    dyp_actividades: str | None = None
    dyp_r8: str | None = None
    dyp_r10: str | None = None
    dyp_consecutivo: str = "Consecutivo 1"
    est_extra: tuple = field(default_factory=tuple)


def _posee(m):
    return f"Posee establecimiento de comercio en {m}"


FUENTES = {
    "CALDAS": FuenteCaracterizacion(
        schema="alcaldia_de_caldas", nombre_municipio="Caldas", rit="uvw_f_rit__caldas",
        rit_fecha_inicio="Fecha inicio de actividades en Caldas", rit_barrio="Barrio",
        sedes_nombre="Nombre comercial del establecimiento en Caldas",
        sedes_direccion="Direccion del establecimiento en Caldas", sedes_barrio="Barrio o vereda",
        sedes_fecha_inicio="Fecha inicio de actividades economicas en el establecimiento",
        sedes_fecha_cancelacion="Fecha de cancelacion",
        dyp="uvw_f_ica_anual__caldas", dyp_actividades="uvw_cq_actividades_gravadas_ica",
        dyp_r8="8 Total ingresos ordinarios y extraordinario del periodo en ",
        dyp_r10="10 TOTAL INGRESOS ORDINARIOS Y EXTRAORDINARIOS DE ESTE MUNIC",
        dyp_consecutivo="Consecutivo"),
    "COPACABANA": FuenteCaracterizacion(
        schema="alcaldia_de_copacabana", nombre_municipio="Copacabana", rit="uvw_f_rit_copacabana",
        rit_tramite="Proceso a realizar", rit_ciiu=("Actividad y codigo CIIU", "Actividad y codigo CIIU 1"),
        rit_fecha_inicio="Fecha de inicio de actividades en el Municipio",
        rit_fecha_cancelacion="Fecha de terminacion de actividades en Copacabana",
        sedes="uvw_cq_datos_del_establecimieto", sedes_nombre="Nombre comercial del establecimiento",
        sedes_direccion="Direccion del establecimiento", sedes_barrio="Sector",
        sedes_fecha_inicio="Fecha de inicio de actividad",
        dyp="uvw_f_ica_anual_presente_aqui_su_declaracion__copacabana",
        dyp_actividades="uvw_cq_actividades_gravadas_presente_aqui_su_declaracion",
        dyp_r8="8 Total ingresos ordinarios y extraordinario del periodo en ",
        dyp_r10="10 TOTAL INGRESOS ORDINARIOS Y EXTRAORDINARIOS DE ESTE MUNIC"),
    "ESTRELLA": FuenteCaracterizacion(
        schema="declaraciones_la_estrella", nombre_municipio="La Estrella", rit="uvw_f_rit_alcaldia_la_estrella",
        rit_tramite="Proceso a realizar", rit_ciiu=("Actividad y codigo CIIU", "Codigo CIIU y actividad Realizada"),
        rit_fecha_cancelacion="Fecha de terminacion de actividades en La Estrella",
        sedes_nombre="Nombre comercial del establecimiento", sedes_direccion="Direccion del establecimiento",
        sedes_barrio="Sector", sedes_fecha_inicio="Fecha de inicio de actividad",
        dyp="uvw_f_ica_anual_presente_aqui_su_declaracion",
        dyp_actividades="uvw_cq_actividades_gravadas_presente_aqui_su_declaracion",
        dyp_r8="8 Total ingresos ordinarios y extraordinario del periodo en tod",
        dyp_r10="10 TOTAL INGRESOS ORDINARIOS Y EXTRAORDINARIOS DE ESTE MUNICIPI",
        est_extra=("Fecha de inicio de actividad economica en el municipio de La Es",)),
    "ENVIGADO": FuenteCaracterizacion(
        schema="alcaldia_de_envigado", nombre_municipio="Envigado", rit="uvw_f_rit_envigado",
        rit_fecha="Fecha de presentacion", rit_fecha_inicio="Fecha inicio de actividades en Envigado",
        rit_fecha_cancelacion="Fecha de cancelacion", rit_barrio="Barrio", sedes=None),
    "SABANETA": FuenteCaracterizacion(
        schema="alcaldia_de_sabaneta", nombre_municipio="Sabaneta", rit="uvw_f_rit__sabaneta",
        rit_fecha_inicio="Fecha inicio de actividades en Sabaneta", rit_barrio="Barrio",
        sedes_nombre="Nombre comercial del establecimiento en Sabaneta",
        sedes_direccion="Direccion del establecimiento en Sabaneta", sedes_barrio="Barrio o vereda",
        sedes_fecha_inicio="Fecha inicio de actividades economicas en el establecimiento",
        sedes_fecha_cancelacion="Fecha de cancelacion"),
}

# Columnas del registro (uvw_establishments_db) comunes a los cinco municipios
EST_COLUMNAS = ["Id Establecimiento", "Nombre del establecimiento", "CedulaNIT del productor",
                "Numero de documento", "Tipo de documento", "Razon Social", "Primer nombre", "Primer apellido",
                "Naturaleza juridica", "Clase de contribuyente", "Numero de establecimientos", "Municipio",
                "Fecha de edicion", "Load Timestamp"]


def fuente(codigo_municipio):
    return FUENTES.get(codigo_municipio)
