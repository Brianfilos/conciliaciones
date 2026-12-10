def cola_envio(request):
    """Vistas filtradas que el usuario tiene agregadas al envío por correo en preparación."""
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    cola = request.session.get("cola_envio", {})
    return {"envio_cola": list(cola.values()), "envio_cola_n": len(cola)}


def version_estaticos(request):
    """Solo en local (DEBUG): `?v=` con la fecha de modificación de los CSS/JS, para que el
    navegador no use una copia vieja de /static/... (p. ej. de otro proyecto que corrió antes
    en 127.0.0.1:8000). En producción vacío: ahí los nombres ya llevan hash (Manifest)."""
    from django.conf import settings
    if not settings.DEBUG:
        return {"static_v": ""}
    import os
    carpeta = settings.BASE_DIR / "static"
    ultimo = 0
    for sub in ("css", "js"):
        try:
            for f in os.scandir(carpeta / sub):
                ultimo = max(ultimo, int(f.stat().st_mtime))
        except OSError:
            pass
    return {"static_v": f"?v={ultimo}"}


def control_cuadre(request):
    """Acceso «Control de cuadre» del menú: solo si el usuario tiene algún proceso habilitado.
    Con uno, va directo a ese proceso; con varios (superusuario), al resumen de descuadres."""
    u = getattr(request, "user", None)
    if u is None or not u.is_authenticated or not getattr(u, "is_admin", False):
        return {}
    from django.urls import reverse
    from etl.services import cuadre_caldas
    procesos = list(cuadre_caldas.procesos_habilitados(u)[:2])
    if not procesos:
        return {}
    url = (reverse("cuadre", args=[procesos[0].id]) if len(procesos) == 1
           else reverse("auditoria") + "?tab=descuadres")
    return {"menu_cuadre_url": url}
