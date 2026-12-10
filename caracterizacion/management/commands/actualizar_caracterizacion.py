"""
Construye un corte de caracterización desde GOBS (solo lectura).

    python manage.py actualizar_caracterizacion --municipio CALDAS
    python manage.py actualizar_caracterizacion --todos
"""
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError

from accounts.models import CustomUser
from caracterizacion.services import corte as corte_srv
from caracterizacion.services.fuentes import FUENTES
from muni.models import Municipio


class Command(BaseCommand):
    help = "Corte de caracterización empresarial desde GOBS (solo lectura)"

    def add_arguments(self, parser):
        parser.add_argument("--municipio")
        parser.add_argument("--todos", action="store_true")
        parser.add_argument("--usuario", type=int)

    def handle(self, *args, **o):
        if not o.get("municipio") and not o.get("todos"):
            raise CommandError("Indique --municipio CODIGO o --todos")
        codigos = list(FUENTES) if o.get("todos") else [o["municipio"].upper()]
        usuario = CustomUser.objects.filter(pk=o["usuario"]).first() if o.get("usuario") else None
        for codigo in codigos:
            m = Municipio.objects.filter(codigo=codigo).first()
            if m is None or codigo not in FUENTES:
                self.stderr.write(f"{codigo}: sin municipio o sin fuente de caracterización")
                continue
            try:
                c = corte_srv.actualizar_desde_gobs(m, usuario)
            finally:
                cache.delete(f"car:actualizar:{m.id}")
            if c.estado == c.COMPLETADO:
                self.stdout.write(f"{codigo}: corte {c.id} con {c.registros.count()} registros "
                                  f"({c.duracion_ms} ms)")
            else:
                self.stderr.write(f"{codigo}: {c.error}")
