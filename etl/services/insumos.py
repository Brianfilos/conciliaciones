"""
Los archivos que se cargan (o que trae el bot) para una ejecución solo hacen falta mientras se
procesan: los datos quedan en la base. Del disco se quitan así:

  * ejecución COMPLETADA → se borran los archivos de todas las ejecuciones anteriores de ese
    proceso; queda solo el juego más reciente, porque dos funciones lo releen:
      - export ICA de Caldas (124 columnas): actividades CIIU de la última ejecución completada;
      - La Estrella: el último CXC de SOFINET, para el siguiente consecutivo de Régimen Simple.
  * ejecución con ERROR → se borran sus propios archivos (sus datos no entraron a la base).

Las ejecuciones que siguen en curso (PENDIENTE / EJECUTANDO) nunca se tocan.
"""
from etl.models import InsumoEjecucion

EN_CURSO = ("PENDIENTE", "EJECUTANDO")


def _borrar(qs):
    """Borra archivo y registro. Devuelve (archivos, bytes)."""
    n = tam = 0
    for ins in qs:
        try:
            if ins.archivo.name and ins.archivo.storage.exists(ins.archivo.name):
                tam += ins.archivo.size
                ins.archivo.delete(save=False)
                n += 1
        except OSError:
            pass  # si el archivo no se puede borrar, al menos se quita el registro
        ins.delete()
    return n, tam


def limpiar_anteriores(ejecucion):
    """Tras una ejecución completada: quita los insumos de las demás ejecuciones terminadas del proceso."""
    return _borrar(InsumoEjecucion.objects
                   .filter(ejecucion__proceso=ejecucion.proceso)
                   .exclude(ejecucion=ejecucion)
                   .exclude(ejecucion__estado__in=EN_CURSO))


def borrar_de(ejecucion):
    return _borrar(InsumoEjecucion.objects.filter(ejecucion=ejecucion))


def limpiar_tras_ejecucion(ejecucion):
    """Llamado por el motor al terminar. Nunca hace fallar la ejecución."""
    try:
        if ejecucion.estado == "COMPLETADO":
            return limpiar_anteriores(ejecucion)
        if ejecucion.estado == "ERROR":
            return borrar_de(ejecucion)
    except Exception:  # noqa: BLE001 - limpiar el disco es secundario a cargar los datos
        pass
    return 0, 0
