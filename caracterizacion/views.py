"""
Vistas de la caracterización empresarial.

Autorización en el backend, en dos capas:
1. accounts.middleware.PermisoModuloMiddleware exige el permiso del catálogo de cada ruta.
2. Cada vista resuelve el municipio con etl.views_reporteria._municipio: solo municipios autorizados
   para el usuario (un ?municipio= ajeno se ignora). Los objetos (cortes, clasificaciones) se buscan
   siempre filtrando por ese municipio.
"""
import re
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_POST

from accounts import permisos
from auditoria.models import EventoAuditoria as EA
from auditoria.registro import registrar
from etl.views_reporteria import _municipio, _seleccionables

from . import metodologia
from .models import ClasificacionComercial, CorteCaracterizacion, ReglaTamano, ValorUVT
from .services import corte as corte_srv
from .services import excel, fuentes, motor

_CIIU = re.compile(r"^\d{4}$")
_ANO = re.compile(r"^\d{4}$")


def _puede(u, accion):
    return permisos.puede(u, "caracterizacion", accion)


def _filtros(request):
    """Solo valores válidos; el texto libre (q) solo para quien puede ver registros individuales."""
    g = request.GET if request.method == "GET" else request.POST
    elegir = lambda k, validos: g.get(k) if g.get(k) in validos else None  # noqa: E731
    f = {
        "estado": elegir("estado", dict(motor.ESTADOS)),
        "ciiu": g.get("ciiu") if _CIIU.match(g.get("ciiu", "")) or g.get("ciiu") == "SIN" else None,
        "seccion": g.get("seccion") if re.fullmatch(r"[A-U]|SIN", g.get("seccion", "")) else None,
        "naturaleza": (g.get("naturaleza") or "").strip()[:40] or None,
        "establecimiento": elegir("establecimiento", {"SI", "NO", "SIN"}),
        "tamano": elegir("tamano", motor.TAMANOS),
        "sector": elegir("sector", set(motor.SECTORES) | {"SIN"}),
        "gastro": (g.get("gastro") or "").strip()[:60] or None,
        "comercial": elegir("comercial", set(motor.COMERCIAL) | {"CANDIDATO", "PENDIENTE", "RECHAZADA", "*"}),
        "alcance": elegir("alcance", {"principal", "cualquiera"}),
        "notifica": elegir("notifica", {"SI", "NO"}),
        "ano_inicio": g.get("ano_inicio") if _ANO.match(g.get("ano_inicio", "")) else None,
        "q": (g.get("q") or "").strip()[:60] or None,
    }
    if f["q"] and not _puede(request.user, "detalle"):
        f["q"] = None
    # Sin «sensibles» la búsqueda no puede usarse para confirmar documentos: solo por nombre.
    f["q_documento"] = bool(f["q"]) and _puede(request.user, "sensibles")
    if f["q"] and not f["q_documento"]:
        f["q"] = re.sub(r"\d[\d.\- ]{4,}", " ", f["q"]).strip() or None
    return f


def _unidad(request):
    g = request.GET if request.method == "GET" else request.POST
    return g.get("unidad") if g.get("unidad") in motor.UNIDADES else "establecimientos"


def _contexto_base(request, municipio):
    sel = _seleccionables(request.user)
    return {
        "municipio_actual": municipio,
        "municipios": list(sel.values("codigo", "nombre")) if sel.count() > 1 else [],
        "puede": {a: _puede(request.user, a) for a in
                  ("detalle", "sensibles", "exportar", "exportar_detalle", "crear", "aprobar", "ejecutar")},
        "tiene_fuente": fuentes.fuente(municipio.codigo) is not None,
    }


@method_decorator(login_required, name="dispatch")
class TableroView(View):
    def get(self, request):
        municipio = _municipio(request)
        if municipio is None:
            return render(request, "caracterizacion/tablero.html", {"datos": None})
        ctx = _contexto_base(request, municipio)
        corte = corte_srv.ultimo(municipio)
        ultimo_intento = CorteCaracterizacion.objects.filter(municipio=municipio).order_by("-creado").first()
        ctx.update({"corte": corte, "ultimo_intento": ultimo_intento,
                    "datos": motor.calcular(corte, _filtros(request), _unidad(request)) if corte else None,
                    "metodologia": metodologia.SECCIONES, "preguntas": metodologia.PREGUNTAS,
                    "fuentes_normativas": metodologia.FUENTES_NORMATIVAS})
        return render(request, "caracterizacion/tablero.html", ctx)


@method_decorator(login_required, name="dispatch")
class DatosView(View):
    def get(self, request):
        municipio = _municipio(request)
        corte = corte_srv.ultimo(municipio) if municipio else None
        if corte is None:
            return JsonResponse({"error": "Sin corte de caracterización"}, status=404)
        return JsonResponse(motor.calcular(corte, _filtros(request), _unidad(request)), json_dumps_params={"default": str})


@method_decorator(login_required, name="dispatch")
class DetalleView(View):
    """Registros que componen un indicador (requiere caracterizacion__detalle, lo exige el middleware)."""

    def get(self, request):
        municipio = _municipio(request)
        corte = corte_srv.ultimo(municipio) if municipio else None
        if corte is None:
            return JsonResponse({"error": "Sin corte de caracterización"}, status=404)
        try:
            pagina = max(1, int(request.GET.get("pagina", "1")))
        except ValueError:
            pagina = 1
        orden = request.GET.get("orden", "nombre")[:30]
        datos = motor.detalle(corte, _filtros(request), _puede(request.user, "sensibles"), orden, pagina)
        registrar(request, "caracterizacion", "consultar_detalle", tipo=EA.ACCESO, municipio=municipio,
                  detalle={"filtros": {k: v for k, v in _filtros(request).items() if v and k != "q"},
                           "busqueda": bool(_filtros(request)["q"]), "pagina": pagina, "total": datos["total"]})
        return JsonResponse(datos, json_dumps_params={"default": str})


@method_decorator(login_required, name="dispatch")
class ExportarView(View):
    LIMITE_CONCURRENCIA_S = 120

    def get(self, request):
        municipio = _municipio(request)
        if municipio is None:
            return redirect("caracterizacion")
        ctx = _contexto_base(request, municipio)
        ctx.update({"corte": corte_srv.ultimo(municipio), "modos": excel.MODOS, "hojas": excel.HOJAS,
                    "filtros": {k: v for k, v in _filtros(request).items() if v},
                    "unidad": _unidad(request), "unidades": motor.UNIDADES})
        return render(request, "caracterizacion/exportar.html", ctx)

    def post(self, request):
        municipio = _municipio(request)
        corte = corte_srv.ultimo(municipio) if municipio else None
        if corte is None:
            messages.error(request, "No hay un corte de caracterización para exportar.")
            return redirect("caracterizacion")
        hojas = [h for h in request.POST.getlist("hojas") if h in dict(excel.HOJAS)]
        modo = request.POST.get("modo") if request.POST.get("modo") in excel.MODOS else "valores"
        con_detalle = _puede(request.user, "detalle") and _puede(request.user, "exportar_detalle")
        sensibles = _puede(request.user, "sensibles") and request.POST.get("sensibles") == "1"
        if "detalle" in hojas and not con_detalle:
            registrar(request, "caracterizacion", "exportar", tipo=EA.SEGURIDAD, resultado="DENEGADO",
                      municipio=municipio, detalle={"motivo": "base detallada sin permiso"})
            hojas.remove("detalle")
        filtros = _filtros(request)
        unidad = _unidad(request)
        llave = f"car:export:{request.user.pk}"
        if not cache.add(llave, 1, self.LIMITE_CONCURRENCIA_S):
            messages.warning(request, "Ya hay una exportación en curso. Espere a que termine.")
            return redirect("caracterizacion_exportar")
        evento = {"tipo": "caracterizacion_xlsx", "modo": modo, "hojas": hojas, "unidad": unidad,
                  "filtros": {k: v for k, v in filtros.items() if v and k != "q"}, "busqueda": bool(filtros["q"]),
                  "sensibles": sensibles, "corte": corte.id}
        try:
            contenido, n, generadas = excel.generar(corte, filtros, unidad, hojas, modo, sensibles=sensibles,
                                                    con_detalle=con_detalle)
        except ValueError as e:
            registrar(request, "caracterizacion", "exportar", tipo=EA.OPERACION, resultado="FALLIDO",
                      municipio=municipio, detalle={**evento, "error": str(e)[:200]})
            messages.error(request, str(e))
            return redirect("caracterizacion_exportar")
        finally:
            cache.delete(llave)
        registrar(request, "caracterizacion", "exportar", tipo=EA.OPERACION, municipio=municipio,
                  detalle={**evento, "registros": n, "hojas_generadas": generadas, "bytes": len(contenido)})
        nombre = f"caracterizacion_{municipio.codigo}_{timezone.localtime():%Y%m%d_%H%M}_{modo}.xlsx"
        resp = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
        resp["Cache-Control"] = "no-store"
        return resp


@login_required
@require_POST
def actualizar(request):
    """Construye un corte nuevo desde GOBS (solo lectura) en un proceso aparte."""
    municipio = _municipio(request)
    if municipio is None or fuentes.fuente(municipio.codigo) is None:
        messages.error(request, "Este municipio no tiene una fuente de caracterización configurada.")
        return redirect("caracterizacion")
    if not cache.add(f"car:actualizar:{municipio.id}", 1, 15 * 60):
        messages.info(request, "Ya hay una actualización en curso para este municipio.")
        return redirect("caracterizacion")
    log_path = Path(settings.BASE_DIR) / "logs" / "caracterizacion.log"
    log_path.parent.mkdir(exist_ok=True)
    with open(log_path, "a") as log:
        subprocess.Popen([sys.executable, str(Path(settings.BASE_DIR) / "manage.py"), "actualizar_caracterizacion",
                          "--municipio", municipio.codigo, "--usuario", str(request.user.pk)],
                         stdout=log, stderr=log, cwd=str(settings.BASE_DIR), start_new_session=True)
    registrar(request, "caracterizacion", "actualizar", tipo=EA.OPERACION, municipio=municipio,
              detalle={"origen": "GOBS (solo lectura)"})
    messages.success(request, "Actualización iniciada. El nuevo corte aparecerá en unos minutos.")
    return redirect("caracterizacion")


@method_decorator(login_required, name="dispatch")
class ClasificacionesView(View):
    """Clasificación comercial: proponer (crear) y decidir (aprobar). Ver datos individuales exige «detalle»."""

    def _ctx(self, request, municipio):
        ctx = _contexto_base(request, municipio)
        corte = corte_srv.ultimo(municipio)
        sens = _puede(request.user, "sensibles")
        mostrar_doc = (lambda d: d) if sens else motor.enmascarar_documento
        mostrar_txt = (lambda t: t) if sens else motor.enmascarar_texto
        candidatos = []
        if corte:
            vistos = set()
            for f in motor.filas_filtradas(corte, {"comercial": "CANDIDATO"}):
                for cat in f["candidato"]:
                    if (f["documento"], cat) not in vistos:
                        vistos.add((f["documento"], cat))
                        # el documento completo nunca va al HTML sin «sensibles»: el botón envía el id del registro
                        candidatos.append({"id_registro": f["id_registro"], "documento": mostrar_doc(f["documento"]),
                                           "nombre": mostrar_txt(f["nombre"]), "categoria": cat,
                                           "categoria_txt": motor.COMERCIAL[cat], "ciiu": f["ciiu_principal"],
                                           "actividad": f["ciiu_principal_desc"], "tamano": motor.TAMANOS[f["tamano"]]})
        clasif = list(ClasificacionComercial.objects.filter(municipio=municipio)
                      .select_related("solicitado_por", "decidido_por")[:300])
        historial = {}
        for ev in EA.objects.filter(modulo="caracterizacion", municipio=municipio,
                                    objeto_repr__in=[f"Clasificación #{c.pk}" for c in clasif]).select_related("usuario"):
            historial.setdefault(ev.objeto_repr, []).append(ev)
        for c in clasif:
            c.documento_mostrar = mostrar_doc(c.documento)
            c.nombre_mostrar = mostrar_txt(c.nombre_referencia)
            c.historial = sorted(historial.get(f"Clasificación #{c.pk}", []), key=lambda e: e.fecha)
        # Doble validación: ¿hay al menos dos usuarios del municipio que puedan proponer y aprobar?
        from accounts.models import CustomUser
        del_mun = [u for u in CustomUser.objects.filter(is_active=True).filter(
            Q(municipio=municipio) | Q(municipios_adicionales=municipio)).distinct()
            if not permisos.es_superadmin(u)]
        aprobadores = [u for u in del_mun if permisos.puede(u, "caracterizacion", "aprobar")]
        proponentes = [u for u in del_mun if permisos.puede(u, "caracterizacion", "crear")]
        ctx.update({"corte": corte, "candidatos": candidatos[:300], "categorias": ClasificacionComercial.CATEGORIAS,
                    "clasificaciones": clasif, "n_aprobadores": len(aprobadores),
                    "doble_validacion_local": len({u.pk for u in aprobadores} | {u.pk for u in proponentes}) >= 2
                                              and len(aprobadores) >= 1})
        return ctx

    def get(self, request):
        municipio = _municipio(request)
        if municipio is None:
            return redirect("caracterizacion")
        if not _puede(request.user, "detalle"):
            raise PermissionDenied("Ver datos individuales requiere el permiso de detalle.")
        return render(request, "caracterizacion/clasificaciones.html", self._ctx(request, municipio))

    def post(self, request):
        municipio = _municipio(request)
        if municipio is None or not _puede(request.user, "detalle"):
            raise PermissionDenied("Ver datos individuales requiere el permiso de detalle.")
        corte = corte_srv.ultimo(municipio)
        id_registro = (request.POST.get("id_registro") or "").strip()[:40]
        if id_registro and corte:
            # propuesta desde un candidato: el documento se resuelve en el servidor (no viaja en el HTML)
            doc = corte.registros.filter(id_registro=id_registro).values_list("documento", flat=True).first() or ""
        else:
            doc = re.sub(r"\D", "", request.POST.get("documento", ""))[:20]
        cat = request.POST.get("categoria")
        campos = {k: (request.POST.get(k) or "").strip() for k in ("motivo", "evidencia", "fuente")}
        if not doc or cat not in dict(ClasificacionComercial.CATEGORIAS) or not all(campos.values()):
            messages.error(request, "Documento, categoría, motivo, evidencia y fuente son obligatorios.")
            return redirect("caracterizacion_clasificaciones")
        existe = corte and corte.registros.filter(documento=doc).exists()
        if not existe:
            messages.error(request, "Ese documento no está en el registro del municipio.")
            return redirect("caracterizacion_clasificaciones")
        nombre = corte.registros.filter(documento=doc).values_list("nombre", flat=True).first() or ""
        c = ClasificacionComercial.objects.create(
            municipio=municipio, documento=doc, id_registro="",   # aplica a la empresa (todas sus sedes)
            categoria=cat, nombre_referencia=nombre[:200],
            motivo=campos["motivo"][:2000], evidencia=campos["evidencia"][:4000], fuente=campos["fuente"][:200],
            solicitado_por=request.user)
        registrar(request, "caracterizacion", "clasificacion_propuesta", tipo=EA.CAMBIO, municipio=municipio,
                  objeto_repr=f"Clasificación #{c.pk}", detalle={"categoria": cat, "documento": f"***{doc[-4:]}"})
        messages.success(request, "Clasificación propuesta. Queda pendiente de validación.")
        return redirect("caracterizacion_clasificaciones")


@login_required
@require_POST
def decidir_clasificacion(request, pk):
    municipio = _municipio(request)
    c = get_object_or_404(ClasificacionComercial, pk=pk, municipio=municipio)
    decision = request.POST.get("decision")
    obs = (request.POST.get("observacion") or "").strip()
    if decision not in ("CONFIRMADA", "RECHAZADA") or not obs:
        messages.error(request, "Elija confirmar o rechazar y escriba la observación.")
        return redirect("caracterizacion_clasificaciones")
    if c.estado != ClasificacionComercial.SUGERIDA:
        messages.error(request, "Esta clasificación ya fue decidida.")
        return redirect("caracterizacion_clasificaciones")
    if c.solicitado_por_id == request.user.pk:   # doble validación: sin excepciones
        messages.error(request, "Quien propone una clasificación no puede aprobarla.")
        return redirect("caracterizacion_clasificaciones")
    c.estado, c.observacion_decision = decision, obs[:2000]
    c.decidido_por, c.decidido_en = request.user, timezone.now()
    c.save()
    registrar(request, "caracterizacion", "clasificacion_decidida", tipo=EA.CAMBIO, municipio=municipio,
              objeto_repr=f"Clasificación #{c.pk}", detalle={"decision": decision, "categoria": c.categoria})
    messages.success(request, "Decisión registrada.")
    return redirect("caracterizacion_clasificaciones")


@method_decorator(login_required, name="dispatch")
class MetodologiaView(View):
    def get(self, request):
        municipio = _municipio(request)
        if municipio is None:
            return redirect("caracterizacion")
        ctx = _contexto_base(request, municipio)
        catalogo = motor.catalogo_gastro(municipio)
        ctx.update({"metodologia": metodologia.SECCIONES, "preguntas": metodologia.PREGUNTAS,
                    "fuentes_normativas": metodologia.FUENTES_NORMATIVAS,
                    "gastronomia": sorted(catalogo.values(), key=lambda c: c.ciiu),
                    "reglas": ReglaTamano.objects.filter(vigente_hasta__isnull=True),
                    "uvt": ValorUVT.objects.all()[:10], "corte": corte_srv.ultimo(municipio)})
        return render(request, "caracterizacion/metodologia.html", ctx)
