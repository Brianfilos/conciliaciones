from auditoria.admin_mixin import AuditoriaAdminMixin, SoloLecturaAdminMixin
from django.contrib import admin
from .models import Municipio, CIIUMunicipio, ConceptoMunicipio

@admin.register(Municipio)
class MunicipioAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ["codigo", "nombre", "prefijo_cxc", "tiene_procesos", "activo"]
    list_editable = ["activo", "tiene_procesos"]

@admin.register(CIIUMunicipio)
class CIIUAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ["municipio", "codigo", "descripcion", "tipo", "tarifa"]
    list_filter = ["municipio", "tipo"]
    search_fields = ["codigo", "descripcion"]

@admin.register(ConceptoMunicipio)
class ConceptoAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ["municipio", "codigo", "descripcion", "tipo_proceso"]
    list_filter = ["municipio", "tipo_proceso"]
