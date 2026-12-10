"""Cambios hechos desde el Django Admin: antes/después por campo, borrados (uno o masivos)."""
from django.forms.models import model_to_dict

from .registro import diff, registrar


def _foto(obj):
    try:
        return {k: (str(v) if v is not None else None) for k, v in model_to_dict(obj).items()}
    except Exception:  # noqa: BLE001
        return {}


class AuditoriaAdminMixin:
    def save_model(self, request, obj, form, change):
        antes = _foto(type(obj).objects.get(pk=obj.pk)) if change and obj.pk else {}
        super().save_model(request, obj, form, change)
        cambios = diff(antes, _foto(obj))
        if cambios or not change:
            from .models import EventoAuditoria as EA
            registrar(request, "admin", "editar" if change else "crear", tipo=EA.CAMBIO, objeto=obj,
                      cambios=cambios, origen="ADMIN", detalle={"modelo": obj._meta.label})

    def delete_model(self, request, obj):
        foto, label, rep = _foto(obj), obj._meta.label, str(obj)
        municipio = _municipio(obj)
        super().delete_model(request, obj)
        from .models import EventoAuditoria as EA
        registrar(request, "admin", "eliminar", tipo=EA.CAMBIO, objeto_repr=rep[:200], municipio=municipio,
                  cambios=diff(foto, {}), origen="ADMIN", detalle={"modelo": label})

    def delete_queryset(self, request, queryset):
        """Acción masiva «Eliminar seleccionados»: un evento con cuántos y cuáles."""
        label = queryset.model._meta.label
        ids = [str(pk) for pk in queryset.values_list("pk", flat=True)[:1000]]
        reps = [str(o)[:80] for o in queryset[:50]]
        total = queryset.count()
        super().delete_queryset(request, queryset)
        from .models import EventoAuditoria as EA
        registrar(request, "admin", "eliminar_masivo", tipo=EA.CAMBIO, origen="ADMIN",
                  objeto_repr=f"{total} × {label}",
                  detalle={"modelo": label, "total": total, "ids": ids, "muestra": reps})


def _municipio(obj):
    from muni.models import Municipio
    if isinstance(obj, Municipio):
        return None  # el municipio se está borrando: no se puede referenciar
    return getattr(obj, "municipio", None) or getattr(getattr(obj, "proceso", None), "municipio", None)


class SoloLecturaAdminMixin:
    """Datos que solo produce el ETL: se consultan en el admin, no se editan ni se borran a mano."""
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
