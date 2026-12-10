from django.conf import settings
from .models import Municipio


def municipio_context(request):
    ctx = {
        'color_primario': '#1B3A6B',
        'color_secundario': '#2d6a9f',
        'color_texto_header': '#ffffff',
        'fuente_principal': 'Montserrat, sans-serif',
        'municipio_actual': None,
        'export_from_email': settings.EXPORT_FROM_EMAIL,
        'SESION_POR_PESTANA': settings.SESION_POR_PESTANA,
        'logo_url': None,
    }
    if request.user.is_authenticated and hasattr(request.user, 'municipio') and request.user.municipio:
        m = request.user.municipio
        ctx.update({
            'municipio_actual': m,
            'color_primario': m.color_primario,
            'color_secundario': m.color_secundario,
            'color_texto_header': m.color_texto_header,
            'fuente_principal': m.fuente_principal,
            'logo_url': m.get_logo_url(),
            'todos_logos': m.get_todos_logos_urls(),
        })
    if request.user.is_authenticated:
        from accounts import permisos, roles
        from accounts.middleware import municipios_seleccionables
        sel = list(municipios_seleccionables(request.user))
        es_super = permisos.es_superadmin(request.user)
        if es_super or len(sel) > 1:
            ctx['selector_municipios'] = sel
            ctx['selector_todos'] = es_super
        p = roles.permisos_de(request.user)
        ctx['nav_admin'] = 'administracion__consultar' in p
        ctx['nav_usuarios'] = 'usuarios__consultar' in p
    return ctx
