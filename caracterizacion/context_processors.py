def menu(request):
    """Pestaña «Caracterización» del menú: solo con el permiso del catálogo."""
    u = getattr(request, "user", None)
    if u is None or not u.is_authenticated:
        return {}
    from accounts.roles import puede
    return {"nav_caracterizacion": puede(u, "caracterizacion", "consultar")}


def entorno(request):
    """Etiqueta del entorno (demostración / local institucional) para no confundir datos sintéticos
    con reales. Solo aparece si ENTORNO_NOMBRE está definido; en producción queda vacío."""
    from django.conf import settings
    nombre = getattr(settings, "ENTORNO_NOMBRE", "")
    if not nombre:
        return {}
    return {"entorno_nombre": nombre, "entorno_fuente": getattr(settings, "ENTORNO_FUENTE", "")}
