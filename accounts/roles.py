"""
Roles de CuadraICA sobre los grupos y permisos de Django.

- El rol de un usuario (CustomUser.rol) es el código de un accounts.Rol; el usuario queda
  en el Group de ese rol (sincronizar_grupo), así `user.has_perm("accounts.<codename>")`
  responde con el sistema de permisos de Django.
- Antiescalamiento: nadie concede un permiso que no tiene, ni asigna un rol con permisos
  que no tiene, ni un rol global si no es Superadministrador.
- Siempre debe quedar al menos un Superadministrador GOBS activo.
"""
from django.contrib.auth.models import Group, Permission
from django.db import transaction

from . import catalogo


def grupo_de(codigo):
    from .models import Rol
    return Rol.objects.filter(codigo=codigo).select_related('grupo').first()


def sincronizar_grupo(sender, instance, **kwargs):
    """post_save del usuario: queda solo en el grupo de su rol (conserva otros grupos ajenos a roles)."""
    from .models import Rol
    rol = Rol.objects.filter(codigo=instance.rol).values_list('grupo_id', flat=True).first()
    de_roles = set(Rol.objects.values_list('grupo_id', flat=True))
    actuales = set(instance.groups.values_list('id', flat=True))
    deseados = (actuales - de_roles) | ({rol} if rol else set())
    if actuales != deseados:
        instance.groups.set(deseados)
    for attr in ('_perm_cache', '_user_perm_cache', '_group_perm_cache'):
        instance.__dict__.pop(attr, None)


def permisos_de(usuario):
    """Codenames del catálogo que tiene el usuario."""
    if not usuario.is_authenticated or not usuario.is_active:
        return set()
    if usuario.is_superuser:
        return set(catalogo.CODENAMES)
    return {p.split('.', 1)[1] for p in usuario.get_all_permissions() if p.startswith('accounts.')}


def puede(usuario, modulo, accion):
    return catalogo.codename(modulo, accion) in permisos_de(usuario)


def superadmins_activos():
    from .models import CustomUser
    return CustomUser.objects.filter(is_active=True, rol='SUPERADMIN')


def es_ultimo_superadmin(usuario):
    return (usuario.rol == 'SUPERADMIN' and usuario.is_active
            and not superadmins_activos().exclude(pk=usuario.pk).exists())


def puede_asignar_rol(actor, rol):
    """El actor puede dar este rol a alguien: tiene todos sus permisos y, si es global, es Superadmin."""
    if not rol.activo and not actor.is_superadmin:
        return False
    if rol.alcance == rol.GLOBAL and not actor.is_superadmin:
        return False
    return rol.codenames() <= permisos_de(actor)


def roles_asignables(actor):
    from .models import Rol
    return [r for r in Rol.objects.filter(activo=True).select_related('grupo') if puede_asignar_rol(actor, r)]


def validar_permisos(actor, rol, codenames):
    """Errores (lista) al fijar `codenames` en `rol` por `actor`. Vacía = válido."""
    errores = []
    desconocidos = set(codenames) - catalogo.CODENAMES
    if desconocidos:
        errores.append('Permisos fuera del catálogo: ' + ', '.join(sorted(desconocidos)))
    if rol.protegido:
        errores.append(f'El rol «{rol.nombre}» está protegido: sus permisos no se modifican.')
    actuales = rol.codenames() if rol.pk else set()
    sobran = (set(codenames) - actuales) - permisos_de(actor)   # solo cuenta lo que se agrega
    if sobran:
        errores.append('No puede conceder permisos que usted no tiene: ' + ', '.join(sorted(sobran)))
    if rol.alcance != rol.GLOBAL:
        globales = set(codenames) & catalogo.SOLO_GLOBAL
        if globales:
            errores.append('Estos permisos solo los tiene un rol de alcance global: ' + ', '.join(sorted(globales)))
    return errores


@transaction.atomic
def fijar_permisos(rol, codenames):
    perms = Permission.objects.filter(content_type__app_label='accounts', codename__in=codenames)
    rol.grupo.permissions.set(perms)


@transaction.atomic
def crear_rol(codigo, nombre, descripcion='', alcance='MUNICIPAL', sistema=False, protegido=False):
    from .models import Rol
    grupo, _ = Group.objects.get_or_create(name=f'CuadraICA · {nombre}')
    return Rol.objects.create(codigo=codigo, nombre=nombre, descripcion=descripcion, alcance=alcance,
                              sistema=sistema, protegido=protegido, grupo=grupo)
