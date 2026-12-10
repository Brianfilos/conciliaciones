"""
Reglas de acceso por municipio (una sola fuente de verdad).

- Cada usuario trabaja con los datos de SU municipio y de sus municipios adicionales.
- El Superadministrador GOBS (rol SUPERADMIN) y el superusuario técnico de Django trabajan
  en todos los municipios, actuales y futuros.
- Borrar datos, ejecuciones, CIIU o conceptos: solo el administrador de ese municipio o el
  Superadministrador.
- Qué puede hacer cada rol en cada módulo: accounts.catalogo / accounts.roles (permisos de Django).
"""


def es_superadmin(usuario):
    return bool(getattr(usuario, 'is_authenticated', False) and usuario.is_active
                and (usuario.is_superuser or usuario.rol == 'SUPERADMIN'))


def municipios_ids(usuario):
    """IDs de los municipios asignados (el real y los adicionales). None = todos (Superadmin)."""
    if es_superadmin(usuario):
        return None
    if not getattr(usuario, 'is_authenticated', False):
        return set()
    cache = usuario.__dict__.get('_municipios_ids')
    if cache is None:
        real = usuario.__dict__.get('_municipio_real_id', usuario.municipio_id)
        cache = {real} if real else set()
        if usuario.pk:
            cache |= set(usuario.municipios_adicionales.values_list('id', flat=True))
        usuario.__dict__['_municipios_ids'] = cache
    return cache


def del_municipio(usuario, municipio):
    """Puede consultar/trabajar con los datos de ese municipio."""
    if municipio is None:
        return es_superadmin(usuario)
    ids = municipios_ids(usuario)
    return ids is None or municipio.id in ids


def es_admin_de(usuario, municipio):
    """Puede borrar y administrar en ese municipio: su administrador o el Superadministrador."""
    if es_superadmin(usuario):
        return True
    return bool(usuario.rol == 'ADMIN' and municipio is not None and municipio.id in municipios_ids(usuario))


def puede(usuario, modulo, accion, municipio=None):
    """Permiso del catálogo y, si se da `municipio`, acceso a ese municipio. Se valida en el backend."""
    from .roles import puede as _puede
    return _puede(usuario, modulo, accion) and (municipio is None or del_municipio(usuario, municipio))
