"""Retención de la auditoría (propuesta en TRAZABILIDAD.md, sección Retención).

Por defecto solo informa. Con --aplicar borra lo vencido y deja un evento con lo que borró.
  * Accesos (ingresos, cierres, sesiones):            AUDITORIA_RETENCION_ACCESOS_DIAS  (def. 730)
  * Operaciones, cambios, errores y seguridad:         AUDITORIA_RETENCION_EVENTOS_DIAS  (def. 1825)
Los eventos ligados a ejecuciones que aún existen no se borran.
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from auditoria.models import EventoAuditoria, SesionUsuario
from auditoria.registro import registrar


class Command(BaseCommand):
    help = "Borra eventos de auditoría vencidos según la política de retención (por defecto, solo informa)."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true")

    def handle(self, *args, **o):
        ahora = timezone.now()
        d_acc = getattr(settings, "AUDITORIA_RETENCION_ACCESOS_DIAS", 730)
        d_ev = getattr(settings, "AUDITORIA_RETENCION_EVENTOS_DIAS", 1825)
        lim_acc, lim_ev = ahora - timedelta(days=d_acc), ahora - timedelta(days=d_ev)

        accesos = EventoAuditoria.objects.filter(modulo="accesos", fecha__lt=lim_acc)
        eventos = (EventoAuditoria.objects.exclude(modulo="accesos").filter(fecha__lt=lim_ev)
                   .filter(ejecucion__isnull=True))
        sesiones = SesionUsuario.objects.filter(inicio__lt=lim_acc).exclude(motivo_cierre="")
        n = {"eventos_acceso": accesos.count(), "eventos": eventos.count(), "sesiones": sesiones.count()}
        self.stdout.write(f"Vencidos: {n}  (accesos > {d_acc} días, resto > {d_ev} días)")
        if not o["aplicar"]:
            self.stdout.write(self.style.WARNING("Solo informe. Para borrar: --aplicar"))
            return
        accesos.para_retencion().delete()
        eventos.para_retencion().delete()
        # Sesiones que ya no tienen eventos que las referencien
        sesiones.filter(eventos__isnull=True).delete()
        registrar(None, "auditoria", "retencion", tipo=EventoAuditoria.CAMBIO, origen="COMANDO",
                  detalle={**n, "dias_accesos": d_acc, "dias_eventos": d_ev})
        self.stdout.write(self.style.SUCCESS("Listo."))
