"""Pantalla de resultado de una ejecución y reporte de errores descargable."""
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.views import View

from accounts import permisos
from etl.models import Ejecucion, IncidenciaEjecucion
from etl.services import cuadre_caldas as cc
from etl.services import reporte_errores as rep

FUENTES = {"GOBS": "GOBS (PostgreSQL)", "ARCHIVO": "Archivo cargado", "MIXTO": "GOBS y archivo",
           "SOFINET": "SOFINET"}


def _ejecucion(request, ejecucion_id):
    e = get_object_or_404(Ejecucion.objects.select_related("proceso__municipio", "usuario"), id=ejecucion_id)
    if not permisos.del_municipio(request.user, e.proceso.municipio):
        from auditoria.registro import registrar
        registrar(request, "etl", "consulta_denegada", tipo="SEGURIDAD", resultado="DENEGADO", objeto=e,
                  objeto_repr=f"Ejecución #{e.pk}")
        return None
    return e


@method_decorator(login_required, name="dispatch")
class ResultadoEjecucionView(View):
    def get(self, request, ejecucion_id):
        e = _ejecucion(request, ejecucion_id)
        if e is None:
            return redirect("municipio_home")
        est = rep.resultado(e)
        qs = e.incidencias.all()
        cat = request.GET.get("tipo", "")
        if cat in dict(IncidenciaEjecucion.CATEGORIAS):
            qs = qs.filter(categoria=cat)
        page = Paginator(qs, 25).get_page(request.GET.get("page", 1))
        cats = rep.resumen_incidencias(e)
        principal = cats[0] if cats else None
        mensaje, accion = "", ""
        if est == rep.FALLIDO:
            x = e.incidencias.first()
            mensaje, accion = (x.descripcion, x.accion) if x else rep.MENSAJES["PROCESAMIENTO_ETL"]
        elif principal:
            mensaje = f"{principal['nombre']}: {principal['n']} incidencia{'s' if principal['n'] != 1 else ''} en {principal['radicados']} radicado{'s' if principal['radicados'] != 1 else ''}."
            accion = principal["solucion"]
        return render(request, "etl/resultado.html", {
            "e": e, "est": est, "est_txt": rep.RESULTADOS[est], "cnt": rep.conteos(e), "cats": cats,
            "page_obj": page, "tipo": cat, "mensaje": mensaje, "accion": accion,
            "fuente": FUENTES.get(e.origen, e.origen or "No registrada"),
            "corregidas": rep.corregidas(e) if e.incidencias.exists() else set(),
            "tecnico": request.user.is_superuser,  # detalle técnico: solo superusuario técnico de Django
 "con_cuadre": cc.aplica(e.proceso),
        })


@method_decorator(login_required, name="dispatch")
class ReporteErroresView(View):
    def get(self, request, ejecucion_id):
        e = _ejecucion(request, ejecucion_id)
        if e is None:
            return redirect("municipio_home")
        nombre, contenido = rep.excel(e)
        from auditoria.registro import registrar
        registrar(request, "exportaciones", "reporte_errores", objeto=e, objeto_repr=nombre, ejecucion=e,
                  municipio=e.proceso.municipio, detalle={"incidencias": e.incidencias.count()})
        resp = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
        return resp
