"""Módulo «Auditoría y trazabilidad» (solo consulta).

Alcance (también en el backend, no solo en el menú):
- superusuario: todos los municipios y los eventos del sistema;
- administrador municipal: solo su municipio;
- operador: sin acceso.
"""
import io
from datetime import datetime, time, timedelta

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.contrib.auth.decorators import login_required
from django.views import View

from etl.models import Ejecucion, Proceso
from muni.models import Municipio

from .models import EventoAuditoria as EA, SesionUsuario
from .registro import registrar
from .sesiones import cerrar_expiradas

TABS = {
    "resumen": "Resumen",
    "accesos": "Accesos",
    "actividades": "Actividades",
    "cambios": "Cambios",
    "procesos": "Procesos",
    "errores": "Errores y seguridad",
    "descuadres": "Descuadres",
}


def _es_super(u):
    from accounts import permisos
    return permisos.es_superadmin(u)


def puede_auditar(user):
    """Superadministrador, o un rol con auditoria__consultar y al menos un municipio asignado."""
    from accounts import permisos
    if permisos.es_superadmin(user):
        return True
    return bool(user.is_authenticated and permisos.puede(user, "auditoria", "consultar")
                and permisos.municipios_ids(user))


def _alcance(user, qs, campo="municipio"):
    """Superadministrador: todo (o el municipio elegido en el selector). Otros: sus municipios."""
    from accounts import permisos
    if permisos.es_superadmin(user):
        return qs if user.municipio_id is None else qs.filter(**{f"{campo}_id": user.municipio_id})
    return qs.filter(**{f"{campo}_id__in": permisos.municipios_ids(user)})


def _fecha(s, fin=False):
    try:
        d = datetime.strptime(s, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    return timezone.make_aware(datetime.combine(d, time.max if fin else time.min))


@method_decorator(login_required, name="dispatch")
class AuditoriaView(View):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not puede_auditar(request.user):
            registrar(request, "auditoria", "consulta_denegada", tipo=EA.SEGURIDAD, resultado=EA.DENEGADO)
            raise PermissionDenied("El módulo de auditoría es solo para administradores.")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        u = request.user
        tab = request.GET.get("tab", "resumen")
        if tab not in TABS:
            tab = "resumen"
        f = {k: request.GET.get(k, "").strip() for k in ("desde", "hasta", "usuario", "municipio", "modulo", "resultado", "q",
                                                        "proceso", "tipo", "ejecucion")}
        if not f["desde"] and tab != "resumen" and not f["ejecucion"]:
            f["desde"] = (timezone.localdate() - timedelta(days=30)).isoformat()
        desde, hasta = _fecha(f["desde"]), _fecha(f["hasta"], fin=True)

        municipios = Municipio.objects.filter(activo=True).order_by("orden", "nombre") if _es_super(u) else []
        mun_id = int(f["municipio"]) if _es_super(u) and f["municipio"].isdigit() else None

        ctx = {"tab": tab, "tabs": TABS, "f": f, "municipios": municipios,
               "resultados": EA.RESULTADOS, "es_super": _es_super(u)}

        if tab == "resumen":
            ctx.update(self._resumen(u))
            return render(request, "auditoria/auditoria.html", ctx)

        if tab == "accesos":
            cerrar_expiradas()
            qs = _alcance(u, SesionUsuario.objects.select_related("usuario", "municipio"))
            if desde:
                qs = qs.filter(inicio__gte=desde)
            if hasta:
                qs = qs.filter(inicio__lte=hasta)
            if mun_id:
                qs = qs.filter(municipio_id=mun_id)
            if f["usuario"]:
                qs = qs.filter(usuario__username__icontains=f["usuario"])
            filas, cab = qs, None
        elif tab == "procesos":
            qs = _alcance(u, Ejecucion.objects.select_related("proceso__municipio", "usuario"), "proceso__municipio")
            if desde:
                qs = qs.filter(fecha_inicio__gte=desde)
            if hasta:
                qs = qs.filter(fecha_inicio__lte=hasta)
            if mun_id:
                qs = qs.filter(proceso__municipio_id=mun_id)
            if f["usuario"]:
                qs = qs.filter(usuario__username__icontains=f["usuario"])
            if f["resultado"] in ("COMPLETADO", "ERROR", "EJECUTANDO", "PENDIENTE"):
                qs = qs.filter(estado=f["resultado"])
            filas = qs
        elif tab == "descuadres":
            ctx.update(self._descuadres(u, mun_id))
            return render(request, "auditoria/auditoria.html", ctx)
        else:
            qs = self._eventos(u, tab, desde, hasta, mun_id, f)
            filas = qs
            if tab == "errores":
                ctx.update(self._ejecuciones_con_errores(request, u, desde, hasta, mun_id, f))

        if request.GET.get("format") == "excel":
            return self._excel(request, tab, filas)

        page = Paginator(filas, 50).get_page(request.GET.get("page", 1))
        ctx.update({"page_obj": page, "filas": page.object_list,
                    "querystring": "&".join(f"{k}={v}" for k, v in f.items() if v) + f"&tab={tab}"})
        return render(request, "auditoria/auditoria.html", ctx)

    # ── consultas ─────────────────────────────────────────────────────────
    def _ejecuciones_con_errores(self, request, u, desde, hasta, mun_id, f):
        """Historial de ejecuciones fallidas o con incidencias (reporte de errores)."""
        from etl.models import IncidenciaEjecucion as IE
        from etl.services import reporte_errores as rep
        qs = _alcance(u, Ejecucion.objects.select_related("proceso__municipio", "usuario"), "proceso__municipio")
        qs = qs.filter(Q(estado="ERROR") | Q(incidencias__isnull=False)).distinct()
        if f["ejecucion"].isdigit():
            qs = qs.filter(pk=int(f["ejecucion"]))
        else:
            if desde:
                qs = qs.filter(fecha_inicio__gte=desde)
            if hasta:
                qs = qs.filter(fecha_inicio__lte=hasta)
        if mun_id:
            qs = qs.filter(proceso__municipio_id=mun_id)
        if f["usuario"]:
            qs = qs.filter(usuario__username__icontains=f["usuario"])
        if f["proceso"].isdigit():
            qs = qs.filter(proceso_id=int(f["proceso"]))
        if f["tipo"] in dict(IE.CATEGORIAS):
            qs = qs.filter(incidencias__categoria=f["tipo"])
        page = Paginator(qs.order_by("-fecha_inicio"), 20).get_page(request.GET.get("epage", 1))
        filas = []
        for e in page.object_list:
            n = e.incidencias.count()
            filas.append({"e": e, "resultado": rep.RESULTADOS[rep.resultado(e)], "n": n,
                          "cats": rep.resumen_incidencias(e)[:3], "corregidos": len(rep.corregidas(e)) if n else 0})
        procesos = _alcance(u, Proceso.objects.select_related("municipio"), "municipio").order_by("municipio__nombre", "nombre")
        return {"ej_err": filas, "ej_page": page, "categorias": IE.CATEGORIAS, "procesos_f": procesos}


    def _eventos(self, u, tab, desde, hasta, mun_id, f):
        qs = _alcance(u, EA.objects.select_related("usuario", "municipio"))
        if tab == "actividades":
            qs = qs.filter(tipo=EA.OPERACION)
        elif tab == "cambios":
            qs = qs.filter(tipo=EA.CAMBIO)
        elif tab == "errores":
            qs = qs.filter(Q(tipo__in=(EA.ERROR, EA.SEGURIDAD)) | Q(resultado__in=(EA.FALLIDO, EA.DENEGADO)))
        if desde:
            qs = qs.filter(fecha__gte=desde)
        if hasta:
            qs = qs.filter(fecha__lte=hasta)
        if mun_id:
            qs = qs.filter(municipio_id=mun_id)
        if f["usuario"]:
            qs = qs.filter(Q(usuario__username__icontains=f["usuario"]) | Q(usuario_texto__icontains=f["usuario"]))
        if f["modulo"]:
            qs = qs.filter(modulo=f["modulo"])
        if f["resultado"] in dict(EA.RESULTADOS):
            qs = qs.filter(resultado=f["resultado"])
        if f["q"]:
            qs = qs.filter(Q(objeto_repr__icontains=f["q"]) | Q(accion__icontains=f["q"]) | Q(objeto_id=f["q"]))
        return qs

    def _resumen(self, u):
        hace30 = timezone.now() - timedelta(days=30)
        ev = _alcance(u, EA.objects.filter(fecha__gte=hace30))
        cerrar_expiradas()
        ses = _alcance(u, SesionUsuario.objects.all())
        ej = _alcance(u, Ejecucion.objects.filter(fecha_inicio__gte=hace30), "proceso__municipio")
        return {
            "kpis": [
                ("Ingresos", ev.filter(modulo="accesos", accion="ingreso").count(), "accesos"),
                ("Ingresos fallidos", ev.filter(accion="ingreso_fallido").count(), "errores"),
                ("Sesiones abiertas", ses.filter(motivo_cierre="").count(), "accesos"),
                ("Ejecuciones", ej.count(), "procesos"),
                ("Ejecuciones con error", ej.filter(estado="ERROR").count(), "procesos"),
                ("Exportaciones y envíos", ev.filter(modulo="exportaciones").count(), "actividades"),
                ("Cambios", ev.filter(tipo=EA.CAMBIO).count(), "cambios"),
                ("Accesos denegados", ev.filter(resultado=EA.DENEGADO).count(), "errores"),
            ],
            "por_modulo": ev.values("modulo").annotate(n=Count("id")).order_by("-n")[:10],
            "recientes": _alcance(u, EA.objects.select_related("usuario", "municipio"))[:15],
        }

    def _descuadres(self, u, mun_id):
        from etl.services import cuadre_caldas
        procesos = _alcance(u, Proceso.objects.select_related("municipio").filter(activo=True))
        if mun_id:
            procesos = procesos.filter(municipio_id=mun_id)
        filas = []
        for p in procesos:
            if cuadre_caldas.aplica(p):
                r = cuadre_caldas.resumen(p)
                pend = sum(v for k, v in r.items() if k not in (cuadre_caldas.CUADRADO, cuadre_caldas.SIN_EVALUAR))
                filas.append({"proceso": p, "r": r, "pendientes": pend})
        return {"descuadres": filas, "estados": cuadre_caldas.ESTADOS}

    # ── exportación ───────────────────────────────────────────────────────
    def _excel(self, request, tab, qs):
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = TABS[tab][:30]
        loc = timezone.localtime
        if tab == "accesos":
            ws.append(["usuario", "municipio", "inicio", "inicio_confirmado", "ultima_actividad", "cierre",
                       "motivo_cierre", "ip", "navegador", "dispositivo"])
            for s in qs[:20000]:
                ws.append([s.usuario.username, getattr(s.municipio, "nombre", ""), loc(s.inicio).replace(tzinfo=None),
                           s.inicio_confirmado, loc(s.ultima_actividad).replace(tzinfo=None),
                           loc(s.cierre).replace(tzinfo=None) if s.cierre else None,
                           s.get_motivo_cierre_display() or "Abierta", s.ip, s.navegador, s.dispositivo])
        elif tab == "procesos":
            ws.append(["id", "uuid", "municipio", "proceso", "usuario", "automatico", "inicio", "fin", "duracion_s",
                       "estado", "origen", "nuevos", "actualizados", "filas_procesadas", "version_reglas",
                       "archivos", "cuadre"])
            for e in qs[:20000]:
                ws.append([e.pk, str(e.uuid or ""), e.proceso.municipio.nombre, e.proceso.nombre, e.usuario.username,
                           e.automatico, loc(e.fecha_inicio).replace(tzinfo=None),
                           loc(e.fecha_fin).replace(tzinfo=None) if e.fecha_fin else None,
                           round(e.duracion_ms / 1000, 1) if e.duracion_ms else None, e.estado, e.origen,
                           e.registros_nuevos, e.registros_duplicados, e.filas_procesadas, e.version_reglas,
                           "; ".join(a.get("nombre") or a.get("campo", "") for a in (e.archivos or [])),
                           str((e.resumen or {}).get("cuadre", ""))])
        else:
            ws.append(["id", "fecha", "usuario", "municipio", "tipo", "modulo", "accion", "objeto", "resultado",
                       "cambios", "detalle", "motivo", "origen", "ip"])
            for e in qs[:20000]:
                ws.append([str(e.pk), loc(e.fecha).replace(tzinfo=None),
                           e.usuario.username if e.usuario else e.usuario_texto, getattr(e.municipio, "nombre", ""),
                           e.get_tipo_display(), e.modulo, e.accion, e.objeto_repr, e.get_resultado_display(),
                           "; ".join(f"{c['campo']}: {c['antes']} → {c['despues']}" for c in (e.cambios or [])),
                           str(e.detalle)[:2000], e.motivo, e.origen, e.ip])
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="000000")
        ws.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        registrar(request, "auditoria", "exportar", detalle={"pestana": tab,
                  "filtros": {k: v for k, v in request.GET.items() if k != "format" and v}})
        resp = HttpResponse(buf.getvalue(),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="auditoria_{tab}_{timezone.localdate():%d-%m-%Y}.xlsx"'
        return resp
