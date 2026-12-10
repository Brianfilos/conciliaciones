"""
Corte con datos SINTÉTICOS (caracterizacion/sintetico.py) para revisar la interfaz sin GOBS.
Queda marcado con fuente SINTETICO y el tablero lo advierte.

    python manage.py demo_caracterizacion --municipio HEADDEMO [--volumen 5000]
"""
from django.core.management.base import BaseCommand, CommandError

from caracterizacion import sintetico
from caracterizacion.services import corte as corte_srv
from muni.models import Municipio


class Command(BaseCommand):
    help = "Crea un corte de caracterización con datos sintéticos (solo para demostración local)"

    def add_arguments(self, parser):
        parser.add_argument("--municipio", required=True)
        parser.add_argument("--volumen", type=int, default=0,
                            help="Registros sintéticos adicionales generados (0 = solo los 16 escenarios)")

    def handle(self, *args, **o):
        m = Municipio.objects.filter(codigo=o["municipio"].upper()).first()
        if m is None:
            raise CommandError("Municipio inexistente")
        datos = sintetico.datos(m.nombre)
        if o["volumen"]:
            import pandas as pd
            extra = sintetico.volumen(o["volumen"], m.nombre)
            datos = {k: pd.concat([datos[k], extra[k]], ignore_index=True) for k in datos}
        c = corte_srv.crear_desde_datos(m, datos, fuente="SINTETICO",
                                        fecha_corte=sintetico.FECHA_CORTE)
        self.stdout.write(f"Corte sintético {c.id} para {m.codigo}: {c.registros.count()} registros")
