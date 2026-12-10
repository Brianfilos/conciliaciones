"""Identificador por request, request actual para los servicios y última actividad de la sesión."""
import uuid

from django.utils import timezone

from .registro import request_actual
from .sesiones import INTERVALO_ACTIVIDAD


class AuditoriaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.traza_id = uuid.uuid4()
        token = request_actual.set(request)
        try:
            if not request.path.startswith("/static/"):
                self._actividad(request)
            return self.get_response(request)
        finally:
            request_actual.reset(token)

    def _actividad(self, request):
        u = getattr(request, "user", None)
        if u is None or not u.is_authenticated:
            return
        from .models import SesionUsuario
        ahora = timezone.now()
        sid = request.session.get("audit_sid")
        ultimo = request.session.get("audit_ts", 0)
        if sid and ahora.timestamp() - ultimo < INTERVALO_ACTIVIDAD:
            return
        if sid and SesionUsuario.objects.filter(pk=sid, motivo_cierre="").update(ultima_actividad=ahora):
            request.session["audit_ts"] = ahora.timestamp()
            return
        # Sesión iniciada antes de activar la auditoría (o cuyo registro se cerró): se abre uno
        # marcando que su inicio real no se conoce.
        from .registro import dispositivo, navegador
        from accounts.seguridad import ip_cliente
        ua = request.META.get("HTTP_USER_AGENT", "")
        s = SesionUsuario.objects.create(
            usuario=u, municipio=getattr(u, "municipio", None), inicio=ahora, inicio_confirmado=False,
            ultima_actividad=ahora, ip=ip_cliente(request), navegador=navegador(ua), dispositivo=dispositivo(ua))
        request.session["audit_sid"] = str(s.pk)
        request.session["audit_ts"] = ahora.timestamp()
