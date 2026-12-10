"""Parámetros iniciales verificados (caracterizacion/parametros.py). Idempotente: no pisa
filas existentes (si alguien ya las editó, se respetan)."""
from django.db import migrations


def cargar(apps, schema_editor):
    from caracterizacion import parametros as p
    Regla = apps.get_model("caracterizacion", "ReglaTamano")
    UVT = apps.get_model("caracterizacion", "ValorUVT")
    Clas = apps.get_model("caracterizacion", "ClasificacionActividad")
    for sector, rangos in p.RANGOS_957.items():
        for tamano, inf, sup in rangos:
            Regla.objects.get_or_create(sector=sector, tamano=tamano, vigente_desde=p.VIGENCIA_957, defaults={
                "limite_inferior": inf, "limite_superior": sup, "unidad": "UVT",
                "fuente_normativa": p.DECRETO_957})
    for ano, (valor, fuente) in p.UVT.items():
        UVT.objects.get_or_create(ano=ano, defaults={"valor": valor, "fuente": fuente})
    for ciiu, titulo, categoria, incluida, just in p.GASTRONOMIA:
        Clas.objects.get_or_create(municipio=None, grupo="GASTRONOMIA", ciiu=ciiu, defaults={
            "descripcion_oficial": titulo, "categoria": categoria, "incluida": incluida, "justificacion": just,
            "vigente_desde": p.VIGENCIA_CIIU, "fuente": p.FUENTE_CIIU, "estado_validacion": "PROPUESTA"})


class Migration(migrations.Migration):
    dependencies = [("caracterizacion", "0001_initial")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
