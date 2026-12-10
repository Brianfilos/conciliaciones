"""Permisos del módulo «Caracterización empresarial».

Crea los permisos nuevos del catálogo y los agrega a los roles del sistema según
accounts.catalogo.ROLES_SISTEMA (matriz autorizada el 2026-12-10: catalogo.CARACTERIZACION_POR_ROL).
«sensibles» solo queda en el Superadministrador. No quita ningún permiso existente ni toca roles
personalizados ni permisos de otros módulos.
"""
from django.db import migrations

NUEVOS = ["caracterizacion__consultar", "caracterizacion__detalle", "caracterizacion__sensibles",
          "caracterizacion__exportar", "caracterizacion__exportar_detalle", "caracterizacion__crear", "caracterizacion__aprobar",
          "caracterizacion__ejecutar"]


def crear(apps, schema_editor):
    from accounts import catalogo
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    Rol = apps.get_model("accounts", "Rol")
    ct, _ = ContentType.objects.get_or_create(app_label="accounts", model="acceso")
    nombres = dict(catalogo.todos())
    perms = {}
    for c in NUEVOS:
        perms[c], _ = Permission.objects.get_or_create(content_type=ct, codename=c,
                                                       defaults={"name": nombres[c][:255]})
    for rol in Rol.objects.filter(codigo__in=list(catalogo.ROLES_SISTEMA)).select_related("grupo"):
        dar = [perms[c] for c in NUEVOS if c in catalogo.ROLES_SISTEMA[rol.codigo]["permisos"]]
        if dar:
            rol.grupo.permissions.add(*dar)


def quitar(apps, schema_editor):
    Permission = apps.get_model("auth", "Permission")
    Permission.objects.filter(content_type__app_label="accounts", codename__in=NUEVOS).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_roles_permisos")]
    operations = [migrations.RunPython(crear, quitar)]
