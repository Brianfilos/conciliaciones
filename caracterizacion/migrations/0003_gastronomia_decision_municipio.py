"""Decisión del usuario (2026-12-10, C3): las panaderías (1081) SÍ cuentan como gastronómicas y
los bares (5630) NO. Con eso queda resuelta la única pregunta abierta del catálogo y las filas
generales pasan a VALIDADA (la gastronomía deja de salir como «Preliminar»).
Solo toca las filas generales (municipio vacío); las de un municipio se respetan."""
from django.db import migrations

DECISION = "Decisión del municipio 2026-12-10 (C3)."


def aplicar(apps, schema_editor):
    Clas = apps.get_model("caracterizacion", "ClasificacionActividad")
    gen = Clas.objects.filter(municipio=None, grupo="GASTRONOMIA")
    gen.filter(ciiu="1081").update(
        incluida=True, categoria="Panaderías",
        justificacion="Panaderías: se cuentan como establecimientos gastronómicos. " + DECISION)
    gen.filter(ciiu="5630").update(
        incluida=False, categoria="Bares (excluidos)",
        justificacion="Bares y cantinas: no se cuentan como gastronómicos. " + DECISION)
    gen.update(estado_validacion="VALIDADA")


def revertir(apps, schema_editor):
    Clas = apps.get_model("caracterizacion", "ClasificacionActividad")
    gen = Clas.objects.filter(municipio=None, grupo="GASTRONOMIA")
    gen.filter(ciiu="1081").update(incluida=False, categoria="Fabricación de alimentos (excluida)",
                                   justificacion="Industria manufacturera, no servicio de comidas.")
    gen.update(estado_validacion="PROPUESTA")


class Migration(migrations.Migration):
    dependencies = [("caracterizacion", "0002_parametros_iniciales")]
    operations = [migrations.RunPython(aplicar, revertir)]
