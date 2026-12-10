"""
Limpieza única de media/insumos_ejecucion/ con la misma regla que ya aplica el motor al
terminar cada ejecución (ver etl/services/insumos.py): de cada proceso queda solo el juego de
archivos de su última ejecución COMPLETADA (más lo de ejecuciones en curso); todo lo demás
se borra, incluidos los huérfanos (archivos sin registro en la base, que quedaban al usar
"Limpiar proceso"). Los datos ya están en la base: los archivos solo eran respaldo.

    python manage.py podar_insumos            # SOLO INFORMA qué se borraría y cuánto se libera
    python manage.py podar_insumos --aplicar  # lo hace
"""
import os
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from etl.models import Ejecucion, InsumoEjecucion, Proceso
from etl.services.insumos import EN_CURSO

CARPETA = "insumos_ejecucion"


def _mb(n):
    return f"{n / 1024 / 1024:,.1f} MB" if n < 1024 ** 3 else f"{n / 1024 ** 3:,.2f} GB"


def ejecuciones_a_conservar():
    """Por proceso, la última ejecución COMPLETADA (la que releen el export ICA de Caldas y el
    consecutivo de Régimen Simple de La Estrella), más las que siguen en curso."""
    ids = set(Ejecucion.objects.filter(estado__in=EN_CURSO).values_list("id", flat=True))
    for proceso_id in Proceso.objects.values_list("id", flat=True):
        ultima = (Ejecucion.objects.filter(proceso_id=proceso_id, estado="COMPLETADO")
                  .order_by("-fecha_inicio").values_list("id", flat=True).first())
        if ultima:
            ids.add(ultima)
    return ids


class Command(BaseCommand):
    help = "Borra los insumos ya procesados (deja el último juego por proceso). Sin --aplicar solo informa."

    def add_arguments(self, parser):
        parser.add_argument("--aplicar", action="store_true", help="Borrar de verdad (sin esto, solo informa)")

    def handle(self, *args, **o):
        raiz = Path(settings.MEDIA_ROOT) / CARPETA
        if not raiz.is_dir():
            self.stdout.write(f"No existe {raiz}")
            return
        conservar = ejecuciones_a_conservar()
        registrados = {}
        for ins in InsumoEjecucion.objects.all():
            if ins.archivo.name:
                registrados[os.path.normcase(str(Path(settings.MEDIA_ROOT) / ins.archivo.name))] = ins

        grupos = defaultdict(lambda: [0, 0])
        plan = []  # (ruta, InsumoEjecucion o None, tamaño)
        for f in raiz.iterdir():
            if not f.is_file():
                continue
            tam = f.stat().st_size
            ins = registrados.pop(os.path.normcase(str(f)), None)
            if ins is not None and ins.ejecucion_id in conservar:
                clave = "Se conservan (último juego de cada proceso / en curso)"
            else:
                clave = ("Se borran: huérfanos (sin registro en la base)" if ins is None
                         else "Se borran: de ejecuciones anteriores")
                plan.append((f, ins, tam))
            grupos[clave][0] += 1
            grupos[clave][1] += tam
        # Registros cuyo archivo ya no existe en disco: se quitan también (salvo los conservados)
        sin_archivo = [ins for ins in registrados.values() if ins.ejecucion_id not in conservar]

        self.stdout.write(f"Carpeta: {raiz}")
        for clave, (n, b) in sorted(grupos.items()):
            self.stdout.write(f"  {clave:58} {n:6} archivos  {_mb(b):>10}")
        if sin_archivo:
            self.stdout.write(f"  Registros sin archivo en disco (se quitan de la base)       {len(sin_archivo):6}")
        self.stdout.write(f"Espacio que se libera: {_mb(sum(t for _, _, t in plan))}")

        if not o["aplicar"]:
            self.stdout.write(self.style.WARNING("Solo informe. Para borrar: --aplicar"))
            return

        liberado = errores = 0
        for f, ins, tam in plan:
            try:
                f.unlink()
                liberado += tam
            except OSError as e:
                errores += 1
                self.stderr.write(f"  {f.name}: {e}")
                continue
            if ins is not None:
                ins.delete()
        for ins in sin_archivo:
            ins.delete()
        self.stdout.write(self.style.SUCCESS(f"Liberado: {_mb(liberado)}" + (f" ({errores} errores)" if errores else "")))
        from auditoria.registro import registrar
        registrar(None, "comando", "podar_insumos", tipo="CAMBIO", origen="COMANDO", detalle={"archivos": len(plan), "bytes": liberado, "errores": errores, "registros_sin_archivo": len(sin_archivo)})

