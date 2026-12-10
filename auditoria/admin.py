"""Admin de solo lectura: los registros de auditoría no se crean, editan ni borran a mano."""
from django.contrib import admin

from .models import EventoAuditoria, SesionUsuario


class SoloLectura(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EventoAuditoria)
class EventoAdmin(SoloLectura):
    list_display = ("fecha", "usuario", "usuario_texto", "municipio", "tipo", "modulo", "accion", "resultado", "objeto_repr")
    list_filter = ("tipo", "resultado", "modulo", "municipio")
    search_fields = ("objeto_repr", "objeto_id", "usuario__username", "usuario_texto", "accion")
    date_hierarchy = "fecha"


@admin.register(SesionUsuario)
class SesionAdmin(SoloLectura):
    list_display = ("usuario", "municipio", "inicio", "ultima_actividad", "cierre", "motivo_cierre", "ip", "navegador", "dispositivo")
    list_filter = ("motivo_cierre", "municipio", "dispositivo")
    search_fields = ("usuario__username",)
    date_hierarchy = "inicio"
