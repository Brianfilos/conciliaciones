"""Control de cuadre de Declare y Pague de Caldas: consulta y descarga del informe de
inconsistencias (no modifica nada). Ver etl/services/cuadre_caldas.py."""
import io

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View

from accounts import permisos
from etl.models import EncabezadoCXC, Proceso
from etl.services import cuadre_caldas as cc
from etl.services import origen_cuadre as oc

PENDIENTES = "PENDIENTES"  # todo lo que no está cuadrado


def _filtrar(qs, estado, q):
    if estado == PENDIENTES:
        qs = qs.exclude(datos_extra__cuadre__estado=cc.CUADRADO)
    elif estado == cc.SIN_EVALUAR:
        qs = qs.exclude(datos_extra__has_key="cuadre")
    elif estado in cc.ESTADOS:
        qs = qs.filter(datos_extra__cuadre__estado=estado)
    if q:
        qs = qs.filter(Q(consecutivo_cxc__icontains=q))
    return qs


@method_decorator(login_required, name="dispatch")
class CuadreView(View):
    def get(self, request, proceso_id):
        proceso = get_object_or_404(Proceso.objects.select_related("municipio"), id=proceso_id)
        if not permisos.del_municipio(request.user, proceso.municipio) or not cc.aplica(proceso):
            return redirect("municipio_home")

        estado = request.GET.get("estado", PENDIENTES)
        q = request.GET.get("q", "").strip()
        qs = _filtrar(EncabezadoCXC.objects.filter(proceso=proceso), estado, q).order_by("consecutivo_cxc")

        if request.GET.get("format") == "excel":
            return self._excel(proceso, qs, request)

        page_obj = Paginator(qs, 50).get_page(request.GET.get("page", 1))
        catalogo = oc.Catalogo(proceso.municipio)
        filas = []
        for enc in page_obj.object_list:
            c = (enc.datos_extra or {}).get("cuadre") or {}
            causas = oc.diagnosticar(enc.datos_extra, catalogo)
            filas.append({"enc": enc, "c": c, "estado": c.get("estado") or cc.SIN_EVALUAR,
                          "causas": causas, "principal": oc.principal(causas)})
        return render(request, "etl/cuadre.html", {
            "proceso": proceso,
            "page_obj": page_obj,
            "filas": filas,
            "estado": estado,
            "q": q,
            "resumen": cc.resumen(proceso),
            "estados": cc.ESTADOS,
            "PENDIENTES": PENDIENTES,
        })

    def _excel(self, proceso, qs, request):
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Inconsistencias"
        ws.append(cc.INFORME_HEADERS + ["origen", "etapa", "causa", "accion_recomendada", "otras_causas"])
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="000000")
        catalogo = oc.Catalogo(proceso.municipio)
        encs = list(qs)
        for enc, fila in zip(encs, cc.filas_informe(encs)):
            causas = oc.diagnosticar(enc.datos_extra, catalogo)
            p = oc.principal(causas) or {}
            otras = [x for x in causas if x is not p]
            ws.append(fila + [p.get("origen_txt", ""), p.get("etapa", ""), p.get("causa", ""), p.get("accion", ""),
                              " | ".join(f"{x['origen_txt']}: {x['causa']}" for x in otras)])
        ws.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        resp = HttpResponse(buf.getvalue(),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = (f'attachment; filename="{proceso.municipio.codigo}_{proceso.codigo}'
                                       f'_cuadre_{timezone.localdate():%d-%m-%Y}.xlsx"')
        from auditoria.registro import registrar  # trazabilidad de la descarga
        registrar(request, "cuadre", "exportar_informe", objeto=proceso,
                  detalle={"filas": qs.count(), "estado": request.GET.get("estado", PENDIENTES)})
        return resp


@method_decorator(login_required, name="dispatch")
class CuadreDetalleView(View):
    """Un radicado, etapa por etapa: fuente → extraído → conceptos → conciliación, con el
    origen de cada inconsistencia y la acción recomendada."""

    def get(self, request, proceso_id, consecutivo):
        proceso = get_object_or_404(Proceso.objects.select_related("municipio"), id=proceso_id)
        if not permisos.del_municipio(request.user, proceso.municipio) or not cc.aplica(proceso):
            return redirect("municipio_home")
        enc = get_object_or_404(EncabezadoCXC.objects.select_related("ejecucion"), proceso=proceso,
                                consecutivo_cxc=consecutivo)
        extra = enc.datos_extra or {}
        c = extra.get("cuadre") or {}
        catalogo = oc.Catalogo(proceso.municipio)
        causas = oc.diagnosticar(extra, catalogo)
        rg, fr = extra.get("renglones") or {}, extra.get("fuente_renglones") or {}
        renglones = [{"k": k, "desc": oc.DESCRIPCION_RENGLON.get(k, ""), "estado": fr.get(k),
                      "estado_txt": oc.ESTADOS_DATO.get(fr.get(k), "no registrado") if fr else "no registrado",
                      "valor": rg.get(k), "homologa": oc.HOMOLOGACION_VIGENTE.get(k, ""),
                      "sin_codigo": k in cc.RENGLONES_SIN_CODIGO and bool(rg.get(k))}
                     for k in cc.RENGLONES_GUARDADOS]
        actividades = []
        occ = {"I": "OCC-0048", "C": "OCC-0047", "S": "OCC-046"}
        for a in extra.get("actividades") or []:
            actividades.append({**a, "estado_txt": oc.ESTADOS_DATO.get(a.get("estado_impuesto"), ""),
                                "en_catalogo": a.get("codigo") in catalogo.tipos,
                                "tipo_catalogo": catalogo.tipos.get(a.get("codigo"), ""),
                                "concepto": occ.get(a.get("clasificacion") or "", "")})
        ultima = (proceso.ejecuciones.filter(estado="COMPLETADO").order_by("-fecha_inicio").first())
        from auditoria.registro import registrar
        from etl.services import detalle_radicado as dr
        from etl.services import simulacion_caldas as sc
        for x in causas:
            p = sc.propuesta_para(x)
            x["propuesta"] = {**p, "confianza_txt": sc.CONFIANZA[p["confianza"]]} if p else None
        simulacion, gobs = None, None
        pid = request.GET.get("simular", "")
        if pid:
            simulacion = sc.simular_radicado(proceso, consecutivo, pid)
            registrar(request, "cuadre", "simular_correccion", objeto=enc, objeto_repr=f"Radicado {consecutivo}", municipio=proceso.municipio,
                      detalle={"propuesta": pid, "estado_simulado": ((simulacion.get("despues") or {}).get("cuadre") or {}).get("estado"),
                               "error": simulacion.get("error")})
            if not simulacion.get("error"):
                d = (simulacion["despues"] or {}).get("cuadre") or {}
                b = (simulacion["antes"] or {}).get("cuadre") or {}
                simulacion["d"], simulacion["b"] = d, b
                simulacion["estado_txt"] = cc.ESTADOS.get(d.get("estado"), d.get("estado"))
                simulacion["estado_antes_txt"] = cc.ESTADOS.get(b.get("estado"), b.get("estado"))
                simulacion["otras"] = [m for m in d.get("motivos") or []]
        if request.GET.get("gobs") == "1":
            gobs = dr.consultar_gobs(proceso, consecutivo)
            registrar(request, "cuadre", "consultar_gobs", objeto=enc, objeto_repr=f"Radicado {consecutivo}", municipio=proceso.municipio,
                      resultado="OK" if gobs.get("disponible") else "FALLIDO", detalle={"mensaje": gobs.get("mensaje")})
            if gobs.get("disponible"):
                for r in renglones:
                    r["gobs"] = gobs["renglones"].get(r["k"])
                    r["gobs_estado"] = oc.ESTADOS_DATO.get(gobs["estados"].get(r["k"]), "No viene en la vista")
                    r["coincide"] = (r["gobs"] or 0) == (r["valor"] or 0) and gobs["estados"].get(r["k"]) == r["estado"]
        tab = request.GET.get("tab") or ("diagnostico" if not gobs else "gobs")
        return render(request, "etl/cuadre_detalle.html", {
            "simulacion": simulacion, "gobs": gobs, "tab": tab,
            "tabs_det": [("diagnostico", "Diagnóstico"), ("gobs", "Declaración en GOBS"), ("fuentes", "Comparación de fuentes"),
                         ("actividades", "Actividades económicas"), ("conceptos", "Conceptos SAIMYR"),
                         ("historial", "Historial y trazabilidad")],
            "hist": dr.historial(proceso, consecutivo),
            "puede_reprocesar": permisos.puede(request.user, "cuadre", "reprocesar", proceso.municipio),
            "proceso": proceso, "enc": enc, "c": c, "estado": c.get("estado") or cc.SIN_EVALUAR,
            "estados": cc.ESTADOS, "causas": causas, "renglones": renglones, "actividades": actividades,
            "conceptos": enc.detalles.order_by("codigo_concepto", "centro_costo"),
            "ultima": ultima, "puede_ciiu": permisos.es_admin_de(request.user, proceso.municipio),
            "con_traza": bool(fr),
        })


def _sim_cache_key(proceso):
    from etl.services import simulacion_caldas as sc
    f = sc.fuente(proceso)
    return (f"sim-caldas-{proceso.pk}-{f['ejecucion'].pk}" if f else None), f


def simulacion_en_cache(proceso, ejecutar=False):
    """Simulación masiva (≈30 s con 1.000 radicados). Se guarda por carga de insumos: una carga
    nueva invalida la anterior. Sin 'base' para no guardar datos de radicados en caché."""
    from django.core.cache import cache
    from etl.services import simulacion_caldas as sc
    key, f = _sim_cache_key(proceso)
    if not key:
        return {"error": "No hay insumos de una carga reciente en el servidor para simular."}
    r = cache.get(key)
    if r is None and ejecutar:
        r = sc.simular(proceso)
        r.pop("base", None)
        cache.set(key, r, 6 * 3600)
    return r


@method_decorator(login_required, name="dispatch")
class SolucionesView(View):
    """Soluciones sugeridas: causas raíz agrupadas, homologación comparativa y simulación."""

    def get(self, request, proceso_id):
        from auditoria.registro import registrar
        from etl.services import homologacion_caldas as hc
        from etl.services import simulacion_caldas as sc
        proceso = get_object_or_404(Proceso.objects.select_related("municipio"), id=proceso_id)
        if not permisos.del_municipio(request.user, proceso.municipio) or not cc.aplica(proceso):
            return redirect("municipio_home")
        ejecutar = request.GET.get("simular") == "1" or request.GET.get("format") == "excel"
        sim = simulacion_en_cache(proceso, ejecutar=ejecutar)
        if ejecutar and sim and not sim.get("error"):
            registrar(request, "cuadre", "simular_soluciones", objeto=proceso,
                      detalle={"fuente": sim["fuente"].pk, "radicados": sim["radicados"],
                               "combinada": sim.get("combinada")})
        if request.GET.get("format") == "excel":
            contenido = hc.excel(proceso, sim if sim and not sim.get("error") else None)
            registrar(request, "cuadre", "exportar_soluciones", objeto=proceso)
            nombre = f"SOLUCIONES_{proceso.municipio.codigo}_{proceso.codigo}_{timezone.localdate():%d-%m-%Y}.xlsx"
            resp = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
            return resp
        resultados = {x["p"]["id"]: x["r"] for x in (sim or {}).get("propuestas", [])} if sim and not sim.get("error") else {}
        propuestas = [{**p, "confianza_txt": sc.CONFIANZA[p["confianza"]], "r": resultados.get(p["id"])}
                      for p in sc.PROPUESTAS]
        return render(request, "etl/soluciones.html", {
            "proceso": proceso, "grupos": hc.agrupar(proceso), "ciiu": hc.comparacion_ciiu(proceso),
            "municipios": hc.MUNICIPIOS, "renglones": hc.RENGLONES, "propuestas": propuestas,
            "sim": sim, "identicos": [m for m in hc.catalogos_identicos() if m["iguales"] == m["caldas"] == m["otro"]],
            "puede_ciiu": permisos.es_admin_de(request.user, proceso.municipio),
        })


@method_decorator(login_required, name="dispatch")
class SolicitarValidacionView(View):
    """Registra la solicitud de validación de una propuesta (etl.Homologacion + Auditoría).
    No envía correos ni aplica nada: decide un usuario autorizado en Administración."""

    def post(self, request, proceso_id):
        from django.contrib import messages
        from etl.services import homologaciones as hs
        proceso = get_object_or_404(Proceso.objects.select_related("municipio"), id=proceso_id)
        if not permisos.del_municipio(request.user, proceso.municipio) or not cc.aplica(proceso):
            return redirect("municipio_home")
        try:
            h, creada = hs.solicitar(proceso, request.POST.get("propuesta", ""), request.user, request,
                                     (request.POST.get("observaciones") or "").strip()[:1000])
            messages.info(request, (f"Solicitud de validación #{h.pk} registrada: «{h.titulo}». " if creada else
                                    f"Ya había una solicitud abierta (#{h.pk}) para «{h.titulo}»; quedó constancia. ")
                          + "No se aplicó ningún cambio.")
        except hs.Rechazo as e:
            messages.error(request, str(e))
        destino = request.POST.get("volver") or ""
        if destino.startswith("/etl/cuadre/"):
            return redirect(destino)
        return redirect("cuadre_soluciones", proceso_id=proceso.id)



@method_decorator(login_required, name="dispatch")
class ReprocesarRadicadoView(View):
    """Reprocesa un solo radicado (administrador del municipio). Usa el motor existente."""

    def post(self, request, proceso_id, consecutivo):
        from django.contrib import messages
        from etl.services import detalle_radicado as dr
        proceso = get_object_or_404(Proceso.objects.select_related("municipio"), id=proceso_id)
        if not permisos.puede(request.user, "cuadre", "reprocesar", proceso.municipio) or not cc.aplica(proceso):
            from auditoria.registro import registrar
            registrar(request, "cuadre", "reprocesar_radicado", tipo="SEGURIDAD", resultado="DENEGADO",
                      objeto_repr=f"Radicado {consecutivo}", municipio=proceso.municipio)
            messages.error(request, "Su rol no permite reprocesar radicados en este municipio.")
            return redirect("cuadre_detalle", proceso_id=proceso_id, consecutivo=consecutivo)
        get_object_or_404(EncabezadoCXC, proceso=proceso, consecutivo_cxc=consecutivo)
        e, antes, despues, motivo = dr.reprocesar(proceso, consecutivo, request.user, request)
        if e is None:
            messages.error(request, f"No se reprocesó: {motivo}")
        elif e.estado != "COMPLETADO":
            messages.error(request, f"El reproceso falló. Ver el resultado de la ejecución #{e.pk}.")
        else:
            messages.success(request, f"Radicado reprocesado (ejecución #{e.pk}): "
                                      f"{cc.ESTADOS.get(antes['estado'])} → {cc.ESTADOS.get(despues['estado'])}.")
        return redirect(f"{request.path.rsplit('/reprocesar/', 1)[0]}/?tab=historial")
