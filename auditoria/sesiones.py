"""Estado de las sesiones: expiración inferida y revocación.

No se inventan horas de cierre: una sesión expirada queda con `cierre` vacío y se muestra
"sin actividad desde <ultima_actividad>". Solo el cierre voluntario y la revocación tienen hora.
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import EventoAuditoria, SesionUsuario

# Escribir ultima_actividad como máximo una vez cada N segundos por sesión
INTERVALO_ACTIVIDAD = 300


def limite_inactividad():
    return timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE)


def cerrar_expiradas(usuario=None):
    """Marca EXPIRADA las sesiones abiertas sin actividad más allá de la vida de la cookie."""
    qs = SesionUsuario.objects.filter(motivo_cierre="", ultima_actividad__lt=limite_inactividad())
    if usuario is not None:
        qs = qs.filter(usuario=usuario)
    return qs.update(motivo_cierre=SesionUsuario.EXPIRADA)


def cerrar_sesiones_django(usuario, excepto=None):
    """Borra las sesiones de Django del usuario (el navegador queda sin sesión válida).
    `excepto`: clave de sesión a conservar (la del administrador que revoca sus propias otras sesiones)."""
    from django.contrib.sessions.models import Session
    n = 0
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        try:
            uid = s.get_decoded().get("_auth_user_id")
        except Exception:  # noqa: BLE001 - sesión corrupta: no es de nadie
            continue
        if uid is not None and str(uid) == str(usuario.pk) and s.session_key != excepto:
            s.delete()
            n += 1
    return n


def revocar(usuario, motivo, request=None):
    """Usuario desactivado, contraseña cambiada o revocación manual: sus sesiones dejan de valer."""
    excepto = request.session.session_key if request is not None and getattr(request, "user", None) == usuario else None
    cerrar_sesiones_django(usuario, excepto)
    n = SesionUsuario.objects.filter(usuario=usuario, motivo_cierre="").update(
        cierre=timezone.now(), motivo_cierre=SesionUsuario.REVOCADA)
    if n:
        from .registro import registrar
        registrar(request, "accesos", "sesiones_revocadas", tipo=EventoAuditoria.SEGURIDAD, objeto=usuario,
                  objeto_repr=usuario.username, municipio=getattr(usuario, "municipio", None),
                  detalle={"sesiones": n}, motivo=motivo)
    return n
