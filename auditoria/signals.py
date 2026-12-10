"""Ingresos, cierres y fallos de autenticación (señales estándar de Django)."""
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from django.utils import timezone

from .models import EventoAuditoria, SesionUsuario
from .registro import dispositivo, navegador, registrar
from . import sesiones


@receiver(user_logged_in)
def al_ingresar(sender, request, user, **kwargs):
    if request is None:
        return
    sesiones.cerrar_expiradas(user)
    from accounts.seguridad import ip_cliente
    ua = request.META.get("HTTP_USER_AGENT", "")
    ahora = timezone.now()
    s = SesionUsuario.objects.create(
        usuario=user, municipio=getattr(user, "municipio", None), inicio=ahora, ultima_actividad=ahora,
        ip=ip_cliente(request), navegador=navegador(ua), dispositivo=dispositivo(ua))
    request.session["audit_sid"] = str(s.pk)
    registrar(request, "accesos", "ingreso", tipo=EventoAuditoria.ACCESO, usuario=user,
              detalle={"navegador": s.navegador, "dispositivo": s.dispositivo})


@receiver(user_logged_out)
def al_salir(sender, request, user, **kwargs):
    if request is None or user is None:
        return
    sid = request.session.get("audit_sid") if hasattr(request, "session") else None
    if sid:
        SesionUsuario.objects.filter(pk=sid, motivo_cierre="").update(
            cierre=timezone.now(), motivo_cierre=SesionUsuario.VOLUNTARIO)
    registrar(request, "accesos", "cierre_sesion", tipo=EventoAuditoria.ACCESO, usuario=user)


@receiver(user_login_failed)
def al_fallar(sender, credentials, request=None, **kwargs):
    """Fallo de autenticación. Solo se guarda el nombre tecleado, nunca la contraseña."""
    nombre = (credentials or {}).get("username", "")
    from accounts.models import CustomUser
    u = CustomUser.objects.filter(username__iexact=nombre).first() if nombre else None
    registrar(request, "accesos", "ingreso_fallido", tipo=EventoAuditoria.SEGURIDAD, usuario=u,
              usuario_texto=nombre, resultado=EventoAuditoria.FALLIDO,
              municipio=getattr(u, "municipio", None))
