"""
Control de "Enviado al municipio" (Caldas).

Cada exportación SAIMYR de Caldas (descarga, correo o selección desde Inicio) marca como
enviados los consecutivos PAGADOS que lleva el archivo. Los pendientes no se marcan: al
municipio solo se le reporta lo pagado, y si se exportan antes de pagarse se marcarán en
la exportación en que salgan ya pagados.
"""
from django.db.models import Exists, OuterRef
from django.utils import timezone

from etl.models import EncabezadoCXC, EnvioMunicipio
from etl.services.reporteria import q_estado_pago

MUNICIPIOS = {"CALDAS"}


def aplica(proceso):
    return proceso.municipio.codigo in MUNICIPIOS


def marcar(proceso, consecutivos, usuario=None, archivo="", origen="EXPORT"):
    """Marca los consecutivos pagados de la lista. Devuelve cuántos quedaron marcados por
    primera vez (los ya enviados conservan su primera fecha)."""
    consecutivos = {str(c).strip() for c in consecutivos if str(c).strip()}
    if not consecutivos or not aplica(proceso):
        return 0
    pagados = set(EncabezadoCXC.objects
                  .filter(proceso=proceso, consecutivo_cxc__in=consecutivos)
                  .filter(q_estado_pago("PAGADO"))
                  .values_list("consecutivo_cxc", flat=True))
    ya = set(EnvioMunicipio.objects.filter(proceso=proceso, consecutivo_cxc__in=pagados)
             .values_list("consecutivo_cxc", flat=True))
    nuevos = pagados - ya
    ahora = timezone.now()
    usuario = usuario if getattr(usuario, "is_authenticated", False) else None
    EnvioMunicipio.objects.bulk_create(
        [EnvioMunicipio(proceso=proceso, consecutivo_cxc=c, fecha=ahora, origen=origen,
                        archivo=archivo[:200], usuario=usuario) for c in sorted(nuevos)],
        ignore_conflicts=True)
    return len(nuevos)


def subconsulta(prefijo=""):
    """Exists() para anotar/filtrar EncabezadoCXC (prefijo="") o DetalleCXC (prefijo="encabezado__")."""
    return Exists(EnvioMunicipio.objects.filter(
        proceso_id=OuterRef(f"{prefijo}proceso_id"),
        consecutivo_cxc=OuterRef(f"{prefijo}consecutivo_cxc")))


def filtrar(qs, valor, prefijo=""):
    """valor: 'SI' / 'NO' (cualquier otro, sin filtro)."""
    valor = (valor or "").upper()
    if valor == "SI":
        return qs.filter(subconsulta(prefijo))
    if valor == "NO":
        return qs.filter(~subconsulta(prefijo))
    return qs
