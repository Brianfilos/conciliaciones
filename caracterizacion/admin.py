from django.contrib import admin

from auditoria.admin_mixin import AuditoriaAdminMixin

from .models import ClasificacionActividad, ClasificacionComercial, CorteCaracterizacion, ReglaTamano, ValorUVT


@admin.register(ClasificacionActividad)
class ClasificacionActividadAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ("ciiu", "descripcion_oficial", "categoria", "incluida", "municipio", "estado_validacion", "actualizado")
    list_filter = ("grupo", "incluida", "estado_validacion", "municipio")
    search_fields = ("ciiu", "descripcion_oficial", "categoria")

    def save_model(self, request, obj, form, change):
        obj.actualizado_por = request.user
        super().save_model(request, obj, form, change)


@admin.register(ReglaTamano)
class ReglaTamanoAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ("sector", "tamano", "limite_inferior", "limite_superior", "unidad", "vigente_desde", "vigente_hasta")
    list_filter = ("sector", "vigente_hasta")


@admin.register(ValorUVT)
class ValorUVTAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ("ano", "valor", "fuente")


@admin.register(CorteCaracterizacion)
class CorteAdmin(admin.ModelAdmin):
    """Solo lectura: los cortes los crea el sistema."""
    list_display = ("municipio", "fecha_corte", "estado", "fuente", "version_reglas", "creado", "duracion_ms")
    list_filter = ("estado", "fuente", "municipio")
    readonly_fields = [f.name for f in CorteCaracterizacion._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ClasificacionComercial)
class ClasificacionComercialAdmin(admin.ModelAdmin):
    """Solo lectura en el Admin: se proponen y deciden en la app (con evidencia y auditoría)."""
    list_display = ("municipio", "categoria", "estado", "solicitado_en", "decidido_en")
    list_filter = ("estado", "categoria", "municipio")
    readonly_fields = [f.name for f in ClasificacionComercial._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
