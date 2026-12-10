from django.shortcuts import redirect


class ForzarCambioPasswordMiddleware:
    """Quien entró con una contraseña temporal no puede usar la app hasta elegir una nueva."""

    EXENTAS = ("/cambiar-password/", "/logout/", "/static/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = getattr(request, "user", None)
        if (u is not None and u.is_authenticated and getattr(u, "debe_cambiar_password", False)
                and not request.path.startswith(self.EXENTAS)):
            return redirect("cambiar_password")
        return self.get_response(request)


CSP = "; ".join([
    "default-src 'self'",
    # Las plantillas usan scripts y estilos en línea; el resto solo puede venir del propio sitio y del CDN de Bootstrap
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net data:",
    "img-src 'self' data: blob:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
])


class CabecerasSeguridadMiddleware:
    """Cabeceras que limitan lo que el navegador puede cargar o ejecutar (freno ante XSS,
    clickjacking y fuga de datos), y evitan que páginas con datos queden en caché."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        r = self.get_response(request)
        r.setdefault("Content-Security-Policy", CSP)
        r.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        r.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if not request.path.startswith("/static/"):
            # Datos de contribuyentes: que un equipo compartido no pueda verlos con el botón "atrás"
            r.setdefault("Cache-Control", "no-store")
        return r


SESION_MUNICIPIO = 'municipio_activo'
TODOS = 'todos'


class MunicipioActivoMiddleware:
    """
    Selector global de municipio. Para el Superadministrador (todos los municipios) y para
    usuarios con varios municipios asignados, cambia `request.user.municipio` SOLO en memoria
    según la sesión; así escudo, procesos, reportería, analítica, auditoría y control de cuadre
    siguen la selección sin tocar cada vista. CustomUser.save() persiste siempre el municipio real.
    "Todos" (municipio = None) solo para el Superadministrador.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        u = getattr(request, 'user', None)
        if u is not None and u.is_authenticated:
            aplicar_municipio_activo(request, u)
        return self.get_response(request)


def municipios_seleccionables(u):
    from muni.models import Municipio
    from . import permisos
    qs = Municipio.objects.filter(activo=True).order_by('orden', 'nombre')
    ids = permisos.municipios_ids(u)
    return qs if ids is None else qs.filter(id__in=ids)


def aplicar_municipio_activo(request, u):
    from . import permisos
    elegido = request.session.get(SESION_MUNICIPIO)
    if elegido is None:
        return
    real = u.municipio_id
    if elegido == TODOS:
        if not permisos.es_superadmin(u):
            request.session.pop(SESION_MUNICIPIO, None)
            return
        u._municipio_real_id = real
        u.municipio = None
        return
    m = municipios_seleccionables(u).filter(pk=elegido).first()
    if m is None:                       # ya no autorizado o inactivo: vuelve a su municipio
        request.session.pop(SESION_MUNICIPIO, None)
        return
    if m.pk != real:
        u._municipio_real_id = real
        u.municipio = m


# nombre de URL → (módulo, acción GET, acción POST). La vista conserva sus propias reglas;
# esto agrega la matriz de permisos (accounts.catalogo) validada en el backend.
PERMISO_POR_URL = {
    'municipio_home': ('inicio', 'consultar', 'consultar'),
    'admin_municipio': ('municipios', 'consultar', 'editar'),
    'cargar_ciiu': ('ciiu', 'consultar', 'editar'),
    'cargar_conceptos': ('conceptos', 'consultar', 'editar'),
    'proceso_list': ('analitica', 'consultar', 'consultar'),
    'dashboard': ('analitica', 'consultar', 'consultar'),
    'buscar_cuenta': ('analitica', 'consultar', 'consultar'),
    'ejecutar_proceso': ('etl', 'consultar', 'ejecutar'),
    'ejecutar_progreso': ('etl', 'consultar', 'consultar'),
    'ejecucion_status': ('etl', 'consultar', 'consultar'),
    'historial': ('etl', 'consultar', 'consultar'),
    'limpiar_proceso': ('etl', 'desactivar', 'desactivar'),
    'resultado_ejecucion': ('etl', 'consultar', 'consultar'),
    'reporte_errores': ('errores', 'exportar', 'exportar'),
    'reporteria': ('reporteria', 'consultar', 'consultar'),
    'reporteria_datos': ('reporteria', 'consultar', 'consultar'),
    'reporteria_buscar': ('reporteria', 'consultar', 'consultar'),
    'reporteria_unicos': ('reporteria', 'consultar', 'consultar'),
    'reporteria_exportar_completo': ('reporteria', 'exportar', 'exportar'),
    'caracterizacion': ('caracterizacion', 'consultar', 'consultar'),
    'caracterizacion_datos': ('caracterizacion', 'consultar', 'consultar'),
    'caracterizacion_metodologia': ('caracterizacion', 'consultar', 'consultar'),
    'caracterizacion_detalle': ('caracterizacion', 'detalle', 'detalle'),
    'caracterizacion_exportar': ('caracterizacion', 'exportar', 'exportar'),
    'caracterizacion_actualizar': ('caracterizacion', 'ejecutar', 'ejecutar'),
    'caracterizacion_clasificaciones': ('caracterizacion', 'detalle', 'crear'),
    'caracterizacion_clasificacion_decidir': ('caracterizacion', 'aprobar', 'aprobar'),
    'exportar': ('exportaciones', 'exportar', 'exportar'),
    'exportar_seleccion': ('exportaciones', 'exportar', 'exportar'),
    'exportar_correo': ('exportaciones', 'ejecutar', 'ejecutar'),
    'envio_agregar': ('exportaciones', 'ejecutar', 'ejecutar'),
    'envio_quitar': ('exportaciones', 'ejecutar', 'ejecutar'),
    'config_correo': ('exportaciones', 'consultar', 'ejecutar'),
    'config_correo_vista': ('exportaciones', 'consultar', 'consultar'),
    'cuadre': ('cuadre', 'consultar', 'consultar'),
    'cuadre_detalle': ('cuadre', 'consultar', 'consultar'),
    'cuadre_soluciones': ('homologaciones', 'consultar', 'consultar'),
    'cuadre_solicitar_validacion': ('homologaciones', 'crear', 'crear'),
    'usuarios': ('usuarios', 'consultar', 'consultar'),
    'usuario_nuevo': ('usuarios', 'crear', 'crear'),
    'usuario_editar': ('usuarios', 'consultar', 'editar'),
    'usuario_accion': ('usuarios', 'editar', 'editar'),
}
# Parámetros GET que cambian la acción requerida
_POR_PARAMETRO = {'format': 'exportar', 'simular': 'simular'}


def permiso_requerido(request, nombre):
    regla = PERMISO_POR_URL.get(nombre) or PERMISO_ADMIN.get(nombre)
    if not regla:
        return None
    modulo, get, post = regla
    accion = post if request.method == 'POST' else get
    if request.method == 'GET' and modulo in ('cuadre', 'homologaciones'):
        for p, a in _POR_PARAMETRO.items():
            if request.GET.get(p):
                accion = a if a != 'exportar' or request.GET.get(p) == 'excel' else accion
    return modulo, accion


# Rutas del centro de administración (accounts/views_admin.py)
PERMISO_ADMIN = {
    'admin_centro': ('administracion', 'consultar', 'consultar'),
    'admin_municipios': ('municipios', 'consultar', 'consultar'),
    'admin_municipio_form': ('municipios', 'consultar', 'editar'),
    'admin_municipio_nuevo': ('municipios', 'crear', 'crear'),
    'admin_roles': ('roles', 'consultar', 'consultar'),
    'admin_rol': ('roles', 'consultar', 'editar'),
    'admin_rol_nuevo': ('roles', 'crear', 'crear'),
    'admin_homologaciones': ('homologaciones', 'consultar', 'consultar'),
    'admin_homologacion': ('homologaciones', 'consultar', 'aprobar'),
    'admin_comparar': ('homologaciones', 'consultar', 'consultar'),
}


class PermisoModuloMiddleware:
    """Exige el permiso del catálogo de la ruta. Sin permiso: 403 y evento DENEGADO en Auditoría."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        u = getattr(request, 'user', None)
        if u is None or not u.is_authenticated:
            return None
        match = getattr(request, 'resolver_match', None)
        regla = permiso_requerido(request, match.url_name if match else None)
        if regla is None:
            return None
        from .roles import puede
        if puede(u, *regla):
            return None
        from auditoria.models import EventoAuditoria as EA
        from auditoria.registro import registrar
        registrar(request, 'accesos', 'permiso_denegado', tipo=EA.SEGURIDAD, resultado='DENEGADO',
                  objeto_repr=request.path[:200], municipio=getattr(u, 'municipio', None),
                  detalle={'modulo': regla[0], 'accion': regla[1], 'ruta': match.url_name})
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied('Su rol no tiene este permiso.')
