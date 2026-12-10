"""
Guarda un corte de caracterización en la base PROPIA de CuadraICA y lo construye desde GOBS.

El corte anterior se conserva (trazabilidad): el tablero usa el último COMPLETADO. Un corte que
falla queda en ERROR con un mensaje limpio (sin rutas, credenciales ni SQL).
"""
import hashlib
import json
import logging
import time

from django.db import transaction
from django.utils import timezone

from caracterizacion.models import (ActividadRegistro, ClasificacionActividad, CorteCaracterizacion,
                                    RegistroEmpresarial, ReglaTamano, ValorUVT)

from . import construir

logger = logging.getLogger(__name__)
VERSION_METODO = "car-1.0"
LOTE = 2000


def version_reglas(municipio=None):
    """Huella de la metodología + parámetros vigentes: mismo corte + misma huella = mismo resultado."""
    datos = {
        "metodo": VERSION_METODO,
        "gastro": list(ClasificacionActividad.objects.filter(grupo="GASTRONOMIA").order_by("id").values_list(
            "municipio_id", "ciiu", "categoria", "incluida", "estado_validacion")),
        "tamano": [(s, t, str(i), str(sup)) for s, t, i, sup in ReglaTamano.objects.filter(
            vigente_hasta__isnull=True).values_list("sector", "tamano", "limite_inferior", "limite_superior")],
        "uvt": [(a, str(v)) for a, v in ValorUVT.objects.values_list("ano", "valor")],
    }
    h = hashlib.sha256(json.dumps(datos, sort_keys=True, default=str).encode()).hexdigest()[:10]
    return f"{VERSION_METODO}+{h}"


@transaction.atomic
def guardar(corte, registros, actividades, calidad):
    """Inserta los registros del corte (por lotes) y lo marca COMPLETADO."""
    objs = [RegistroEmpresarial(corte=corte, **r) for r in registros]
    RegistroEmpresarial.objects.bulk_create(objs, batch_size=LOTE)
    ids = dict(RegistroEmpresarial.objects.filter(corte=corte).values_list("id_registro", "id"))
    acts = [ActividadRegistro(registro_id=ids[rid], ciiu=a["ciiu"], descripcion=a["descripcion"][:250],
                              origen=a["origen"], principal=a["principal"], ingresos=a["ingresos"], ano=a["ano"])
            for rid, lista in actividades.items() if rid in ids for a in lista]
    ActividadRegistro.objects.bulk_create(acts, batch_size=LOTE)
    corte.resumen = {"calidad": calidad, "disponibilidad": construir.disponibilidad(registros),
                     "actividades": len(acts)}
    corte.estado = CorteCaracterizacion.COMPLETADO
    corte.version_reglas = version_reglas(corte.municipio)
    corte.save()
    return corte


def crear_desde_datos(municipio, datos, usuario=None, fuente="GOBS", fecha_corte=None, datos_al=None):
    """Construye y guarda un corte a partir de DataFrames (GOBS o sintéticos)."""
    fecha_corte = fecha_corte or timezone.localdate()
    if datos_al is not None and timezone.is_naive(datos_al):
        datos_al = timezone.make_aware(datos_al)
    inicio = time.monotonic()
    corte = CorteCaracterizacion.objects.create(municipio=municipio, fecha_corte=fecha_corte, usuario=usuario,
                                                fuente=fuente, datos_al=datos_al)
    try:
        registros, actividades, calidad = construir.construir(datos, municipio.nombre, fecha_corte)
        guardar(corte, registros, actividades, calidad)
    except Exception as e:
        from etl.services.reporte_errores import _limpiar
        corte.estado, corte.error = CorteCaracterizacion.ERROR, _limpiar(f"{type(e).__name__}: {e}")
        corte.save(update_fields=["estado", "error"])
        raise
    corte.duracion_ms = int((time.monotonic() - inicio) * 1000)
    corte.save(update_fields=["duracion_ms"])
    return corte


def actualizar_desde_gobs(municipio, usuario=None):
    """Lee GOBS (solo lectura) y guarda un corte nuevo. Devuelve el corte (COMPLETADO o ERROR)."""
    from etl.services.reporte_errores import _limpiar
    from . import extraccion
    hoy = timezone.localdate()
    try:
        datos = extraccion.leer(municipio.codigo, hoy.year)
    except Exception as e:  # noqa: BLE001 - GOBS no disponible: queda registrado, sin credenciales
        logger.exception("Caracterización: no se pudo leer GOBS para %s", municipio.codigo)
        return CorteCaracterizacion.objects.create(
            municipio=municipio, fecha_corte=hoy, usuario=usuario, estado=CorteCaracterizacion.ERROR,
            error=_limpiar(f"{type(e).__name__}: {e}"))
    datos_al = datos.pop("datos_al", None)
    if datos_al is not None and timezone.is_naive(datos_al):
        datos_al = timezone.make_aware(datos_al)
    try:
        return crear_desde_datos(municipio, datos, usuario=usuario, fecha_corte=hoy, datos_al=datos_al)
    except Exception:  # noqa: BLE001 - el corte ya quedó en ERROR con mensaje limpio
        logger.exception("Caracterización: falló el corte de %s", municipio.codigo)
        return CorteCaracterizacion.objects.filter(municipio=municipio).order_by("-creado").first()


def ultimo(municipio):
    return (CorteCaracterizacion.objects.filter(municipio=municipio, estado=CorteCaracterizacion.COMPLETADO)
            .order_by("-creado").first())
