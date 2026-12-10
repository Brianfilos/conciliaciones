"""
Detalle de un radicado (Caldas DYP): consulta de solo lectura a GOBS, reproceso de un único
radicado e historial antes / después.

- La consulta a GOBS usa la conexión existente (gobs_pg) con SELECT filtrado por consecutivo.
  Respeta la bandera GOBS_PG_ENABLED: si está apagada, no se conecta.
- El reproceso usa el motor existente (MotorETL) con los datos de ese radicado. Crea una
  ejecución trazable, actualiza el radicado por el control de duplicados (no lo duplica),
  no borra los insumos de la carga completa y no trae todo GOBS.
"""
import pandas as pd

from etl.services import cuadre_caldas as cc


def _renglones_de(dec_row):
    cols = {k: cc.col_renglon(dec_row.index, k) for k in cc.RENGLONES_GUARDADOS if k != "31v"}
    cols["31v"] = next((c for c in dec_row.index if "Digite valor sanciones" in str(c)), None)
    valores, estados = {}, {}
    for k, c in cols.items():
        v = dec_row.get(c) if c else None
        estados[k] = cc.estado_dato(v) if c else "ausente"
        n = pd.to_numeric(v, errors="coerce") if c else None
        valores[k] = None if n is None or pd.isna(n) else float(n)
    return valores, estados


def consultar_gobs(proceso, consecutivo):
    """{"disponible", "mensaje", "renglones", "estados", "completa", "faltan", "actividades"}."""
    from etl.services import gobs_pg
    fuente = gobs_pg.fuente_para(proceso.municipio.codigo, proceso.codigo)
    if fuente is None:
        motivo = ("La conexión a GOBS está deshabilitada en este entorno." if not gobs_pg.habilitado()
                  else "Este proceso no tiene vista configurada en GOBS.")
        return {"disponible": False, "mensaje": motivo}
    try:
        datos, meta = gobs_pg.cargar(fuente, consecutivos=[consecutivo])
    except Exception as exc:  # noqa: BLE001 - mensaje para el usuario; el detalle va limpio al log técnico
        import logging
        from etl.services.reporte_errores import _limpiar
        logging.getLogger("auditoria").warning("Consulta GOBS del radicado %s: %s: %s", consecutivo,
                                               type(exc).__name__, _limpiar(str(exc), 300))
        return {"disponible": False, "mensaje": "No se pudo leer GOBS en este momento. Intente más tarde."}
    dec = datos.get("declaraciones")
    if dec is None or dec.empty:
        return {"disponible": False, "mensaje": f"GOBS no devolvió la declaración {consecutivo} en la vista configurada."}
    valores, estados = _renglones_de(dec.iloc[0])
    faltan = [k for k, e in estados.items() if e == "ausente"]
    act = datos.get("actividades")
    actividades = []
    if act is not None and not act.empty:
        ccol = next((c for c in act.columns if "codificaci" in str(c).lower() or "ciiu" in str(c).lower()), None)
        vcol = next((c for c in act.columns if "impuestos de industria" in str(c).lower()), None)
        for _, a in act.iterrows():
            actividades.append({"codigo": str(a.get(ccol, ""))[:120] if ccol else "",
                                "impuesto": pd.to_numeric(a.get(vcol), errors="coerce") if vcol else None,
                                "estado": cc.estado_dato(a.get(vcol)) if vcol else "ausente"})
    return {
        "disponible": True, "renglones": valores, "estados": estados, "faltan": faltan,
        "completa": not faltan,
        "mensaje": ("La vista de GOBS trae todos los renglones del formulario." if not faltan else
                    f"Vista parcial: la vista de GOBS no trae los renglones {', '.join(faltan)}. "
                    "No es la declaración completa; el formulario original se consulta en GOBS."),
        "datos_al": meta.get("datos_al"), "actividades": actividades,
    }


def datos_del_radicado(proceso, consecutivo):
    """({"declaraciones": df, "actividades": df}, origen) con solo ese radicado, o (None, motivo)."""
    return datos_de_radicados(proceso, [consecutivo])


def datos_de_radicados(proceso, consecutivos):
    """Insumos solo de esos radicados: de GOBS (solo lectura) si está habilitado, si no de la
    última carga en el servidor. (None, motivo) si no hay de dónde."""
    from etl.services import gobs_pg
    from etl.services import simulacion_caldas as sc
    consecutivos = [str(c) for c in consecutivos]
    fuente = gobs_pg.fuente_para(proceso.municipio.codigo, proceso.codigo)
    if fuente is not None:
        datos, _ = gobs_pg.cargar(fuente, consecutivos=consecutivos)
        if datos.get("declaraciones") is not None and not datos["declaraciones"].empty:
            return datos, "GOBS"
    f = sc.fuente(proceso)
    if not f:
        return None, "No hay insumos de una carga reciente en el servidor ni conexión a GOBS."
    datos = sc._filtrar(sc._leer(f["archivos"]), set(consecutivos))
    if datos["declaraciones"].empty:
        return None, (f"El radicado no está en la última carga (#{f['ejecucion'].pk})." if len(consecutivos) == 1
                      else f"Ninguno de los radicados está en la última carga (#{f['ejecucion'].pk}).")
    return datos, "ARCHIVO"


def reprocesar_lote(proceso, consecutivos, usuario, request=None, motivo=""):
    """Reprocesa varios radicados en una sola ejecución. Devuelve (ejecucion, filas, mensaje);
    filas = [{"radicado", "antes", "despues"}]. Usa el motor existente (control de duplicados)."""
    from etl.models import EncabezadoCXC, Ejecucion
    from etl.services.motor import MotorETL
    encs = {e.consecutivo_cxc: e for e in EncabezadoCXC.objects.filter(proceso=proceso, consecutivo_cxc__in=consecutivos)
            .prefetch_related("detalles")}
    antes = {c: foto(e) for c, e in encs.items()}
    datos, origen = datos_de_radicados(proceso, list(encs))
    if datos is None:
        return None, [], origen
    e = Ejecucion.objects.create(proceso=proceso, usuario=usuario)
    MotorETL(e).ejecutar(datos, {"radicados": len(encs), "motivo": motivo[:200]},
                         limpiar_insumos=False, consultar_gobs=False)
    Ejecucion.objects.filter(pk=e.pk).update(origen=origen)
    e.refresh_from_db()
    filas = []
    for enc in EncabezadoCXC.objects.filter(pk__in=[x.pk for x in encs.values()]).prefetch_related("detalles"):
        filas.append({"radicado": enc.consecutivo_cxc, "antes": antes[enc.consecutivo_cxc], "despues": foto(enc)})
    return e, filas, ""


def foto(enc):
    """Estado del radicado para comparar antes / después."""
    c = (enc.datos_extra or {}).get("cuadre") or {}
    return {"estado": c.get("estado") or cc.SIN_EVALUAR, "diferencia": c.get("diferencia"),
            "esperado": c.get("esperado"), "procesado": c.get("procesado"),
            "conceptos": {d.codigo_concepto + (f" ({d.centro_costo})" if d.centro_costo else ""): float(d.valor_total)
                          for d in enc.detalles.all()},
            "motivos": c.get("motivos") or []}


def correcciones_relacionadas(proceso, enc, desde):
    """Cambios de parametrización CIIU (auditados) sobre los códigos de este radicado desde `desde`."""
    from auditoria.models import EventoAuditoria
    codigos = {a.get("codigo") for a in (enc.datos_extra or {}).get("actividades") or [] if a.get("codigo")}
    if not codigos:
        return []
    qs = EventoAuditoria.objects.filter(modulo="ciiu", municipio=proceso.municipio, resultado="OK")
    if desde:
        qs = qs.filter(fecha__gte=desde)
    return [{"fecha": e.fecha.isoformat(), "usuario": e.usuario.username if e.usuario else e.usuario_texto,
             "accion": e.accion, "objeto": e.objeto_repr,
             "cambios": [f"{x['campo']}: {x['antes']} → {x['despues']}" for x in (e.cambios or [])]}
            for e in qs.select_related("usuario").order_by("fecha") if e.objeto_repr in codigos or e.accion == "importar"][:20]


def reprocesar(proceso, consecutivo, usuario, request=None):
    """Reprocesa un único radicado con el motor. Devuelve (ejecucion, antes, despues, mensaje)."""
    from auditoria.registro import registrar
    from etl.models import EncabezadoCXC, Ejecucion
    from etl.services.motor import MotorETL
    enc = EncabezadoCXC.objects.get(proceso=proceso, consecutivo_cxc=consecutivo)
    antes = foto(enc)
    ultima_vez = (proceso.ejecuciones.filter(estado="COMPLETADO").order_by("-fecha_inicio")
                  .values_list("fecha_inicio", flat=True).first())
    datos, origen = datos_del_radicado(proceso, consecutivo)
    if datos is None:
        return None, antes, None, origen
    e = Ejecucion.objects.create(proceso=proceso, usuario=usuario)
    MotorETL(e).ejecutar(datos, {"radicado": consecutivo}, limpiar_insumos=False, consultar_gobs=False)
    Ejecucion.objects.filter(pk=e.pk).update(origen=origen)   # el motor ve DataFrames y diría "GOBS"
    e.refresh_from_db()
    enc.refresh_from_db()
    despues = foto(enc)
    registrar(request, "cuadre", "reprocesar_radicado", objeto=enc, objeto_repr=f"Radicado {consecutivo}",
              ejecucion=e, municipio=proceso.municipio,
              resultado="OK" if e.estado == "COMPLETADO" else "FALLIDO",
              detalle={"radicado": consecutivo, "origen_datos": origen, "antes": antes, "despues": despues,
                       "correcciones": correcciones_relacionadas(proceso, enc, ultima_vez)})
    return e, antes, despues, ""


def historial(proceso, consecutivo):
    """Ejecuciones con incidencias de este radicado y reprocesos individuales (antes / después)."""
    from auditoria.models import EventoAuditoria
    from etl.models import IncidenciaEjecucion
    inc = (IncidenciaEjecucion.objects.filter(ejecucion__proceso=proceso, radicado=consecutivo)
           .select_related("ejecucion__usuario").order_by("-ejecucion_id", "id"))
    por_ej = {}
    for x in inc:
        por_ej.setdefault(x.ejecucion, []).append(x)
    reprocesos = (EventoAuditoria.objects.filter(modulo="cuadre", accion="reprocesar_radicado",
                                                 detalle__radicado=consecutivo, municipio=proceso.municipio)
                  .select_related("usuario").order_by("-fecha")[:20])
    otros = (EventoAuditoria.objects.filter(modulo="cuadre", accion__in=("simular_correccion", "consultar_gobs"),
                                            municipio=proceso.municipio, objeto_repr=f"Radicado {consecutivo}")
             .select_related("usuario").order_by("-fecha")[:20])
    return {"ejecuciones": list(por_ej.items())[:15], "reprocesos": reprocesos, "otros": otros}
