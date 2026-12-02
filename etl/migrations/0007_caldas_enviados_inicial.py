"""
Carga inicial de «Enviado al municipio» para Caldas: los consecutivos de los archivos SAIMYR
de la carpeta MUNICIPIOS/CALDAS/INSUMOS/FIJOS/ENVIADOS (enviados hasta el 1-dic-2026) que
estén PAGADOS en GOBS al aplicar la migración. La carpeta no se sube al repo, por eso se
guardó aparte solo la lista de consecutivos (sin datos de contribuyentes) en
etl/data/caldas_enviados_hasta_2026-12-01.json: {consecutivo: [archivo, fecha del archivo]}.
"""
import json
from datetime import datetime, time
from pathlib import Path

from django.db import migrations
from django.db.models import Q
from django.utils import timezone

DATOS = Path(__file__).resolve().parent.parent / "data" / "caldas_enviados_hasta_2026-12-01.json"
PAGADO = ("PAGO REALIZADO", "PAGADAS POR OTROS BANCOS")  # = reporteria._ESTADOS_PAGADO


def cargar(apps, schema_editor):
    Encabezado = apps.get_model("etl", "EncabezadoCXC")
    Envio = apps.get_model("etl", "EnvioMunicipio")
    enviados = json.loads(DATOS.read_text(encoding="utf-8"))
    pagado = Q()
    for e in PAGADO:
        pagado |= Q(estado_pago__icontains=e)
    filas = (Encabezado.objects.filter(proceso__municipio__codigo="CALDAS", consecutivo_cxc__in=list(enviados))
             .filter(pagado).values_list("proceso_id", "consecutivo_cxc"))
    tz = timezone.get_current_timezone()
    nuevos = []
    for proceso_id, consec in filas:
        archivo, fecha = enviados[consec]
        cuando = timezone.make_aware(datetime.combine(datetime.strptime(fecha, "%Y-%m-%d").date(), time(12)), tz)
        nuevos.append(Envio(proceso_id=proceso_id, consecutivo_cxc=consec, fecha=cuando,
                            origen="ARCHIVO", archivo=archivo[:200]))
    Envio.objects.bulk_create(nuevos, ignore_conflicts=True, batch_size=500)


def deshacer(apps, schema_editor):
    apps.get_model("etl", "EnvioMunicipio").objects.filter(origen="ARCHIVO").delete()


class Migration(migrations.Migration):
    dependencies = [("etl", "0006_envio_municipio")]
    operations = [migrations.RunPython(cargar, deshacer)]
