"""
Reporte de errores de procesamiento: clasifica fallos e inconsistencias de una ejecución,
los guarda como historial (IncidenciaEjecucion) y arma el Excel descargable.

Seguridad: al usuario municipal solo llegan mensajes comprensibles. El traceback y los textos
técnicos quedan en IncidenciaEjecucion.detalle_tecnico / Ejecucion.error_log, visibles solo
para superusuarios. Nada se atribuye al contribuyente sin evidencia (ver origen_cuadre).
"""
import io
import logging
import re
from decimal import Decimal

logger = logging.getLogger("auditoria")

# ── estados del resultado ────────────────────────────────────────────────────
OK = "COMPLETADO"
SIN_NUEVOS = "SIN_NUEVOS"
ADVERTENCIAS = "ADVERTENCIAS"
PARCIAL = "PARCIAL"
PEND_VALIDACION = "PENDIENTE_VALIDACION"
FALLIDO = "FALLIDO"
EN_CURSO = "EN_CURSO"

RESULTADOS = {
    OK: "Completado correctamente",
    SIN_NUEVOS: "Completado sin registros nuevos",
    ADVERTENCIAS: "Completado con advertencias",
    PARCIAL: "Completado parcialmente",
    PEND_VALIDACION: "Pendiente de validación",
    FALLIDO: "Fallido",
    EN_CURSO: "En curso",
}

# Mensaje para el usuario y acción, por categoría de fallo total
MENSAJES = {
    "CONEXION_GOBS": ("No se pudo leer la información de GOBS.",
                      "Intentar de nuevo más tarde o cargar los archivos manualmente. Si persiste, avisar a soporte técnico."),
    "CONEXION_SOFINET": ("No se pudo descargar la cartera desde SOFINET.",
                         "Intentar de nuevo más tarde o cargar el archivo de SOFINET manualmente."),
    "ARCHIVO_INCORRECTO": ("El archivo cargado no se pudo abrir: no es el formato esperado o está dañado.",
                           "Verificar que sea el archivo correcto (Excel .xlsx o CSV, según el insumo) y volver a cargarlo."),
    "ESTRUCTURA_INVALIDA": ("El archivo se abrió, pero su estructura no es la esperada (vacío o con filas mal formadas).",
                            "Descargar de nuevo el archivo desde la fuente, sin editarlo, y volver a cargarlo."),
    "COLUMNAS_FALTANTES": ("Al archivo le faltan columnas que el proceso necesita.",
                           "Confirmar que es el reporte correcto y que no se le quitaron ni renombraron columnas."),
    "DATOS_INVALIDOS": ("Hay datos con un formato que no se pudo interpretar (fechas o valores).",
                        "Revisar el archivo de origen; si viene así de la fuente, reportarlo a soporte técnico."),
    "BASE_DATOS": ("No se pudieron guardar los resultados en la base de datos.",
                   "Intentar de nuevo. Si persiste, avisar a soporte técnico: no se guardó ningún registro parcial."),
    "INTERNO": ("El aplicativo no tiene configurado este proceso para el municipio.",
                "Avisar a soporte técnico."),
    "PROCESAMIENTO_ETL": ("El procesamiento se detuvo por un error inesperado.",
                          "Avisar a soporte técnico con el identificador de ejecución. No se guardó ningún registro parcial."),
}

# origen_cuadre → categoría y severidad
_POR_ORIGEN = {
    "PARAM_CIIU": ("CIIU_NO_HOMOLOGADO", "ADVERTENCIA"),
    "HOMOLOGACION": ("SAIMYR_FALTANTE", "ADVERTENCIA"),
    "REGLA": ("CONCILIACION", "ADVERTENCIA"),
    "FUENTE": ("INCONSISTENCIA_DECLARACION", "ADVERTENCIA"),
    "DECLARACION": ("INCONSISTENCIA_DECLARACION", "ADVERTENCIA"),
    "PENDIENTE": ("INCONSISTENCIA_DECLARACION", "ADVERTENCIA"),
    "PROCESAMIENTO": ("PROCESAMIENTO_ETL", "CRITICO"),
}

# Posibles soluciones por categoría (hoja Diagnóstico)
SOLUCIONES = {
    "CIIU_NO_HOMOLOGADO": "El municipio confirma el tipo (I/C/S) del código y lo carga en Codificación CIIU; luego se reprocesa.",
    "SAIMYR_FALTANTE": "Obtener del municipio / SAIMYR el código del renglón; hasta entonces el radicado no se envía.",
    "CONCILIACION": "El municipio debe decidir la regla tributaria pendiente; mientras tanto el radicado no se envía a SAIMYR.",
    "INCONSISTENCIA_DECLARACION": "Consultar la declaración original en GOBS para confirmar si el dato viene así de la declaración o se perdió en la fuente.",
    "PROCESAMIENTO_ETL": "Revisión técnica con el identificador de ejecución.",
    **{k: v[1] for k, v in MENSAJES.items()},
}


def _limpiar(texto, n=220):
    """Mensaje sin rutas, credenciales ni SQL: apto para el usuario municipal."""
    t = str(texto or "")
    t = re.sub(r"[A-Za-z]:\\[^\s'\"]+|(?<![\w.])/(?:[\w.-]+/)+[\w.-]*", "[ruta]", t)
    t = re.sub(r"(?i)(password|passwd|clave|pwd|token|user|usuario)\s*[=:]\s*\S+", r"\1=***", t)
    t = re.sub(r"(?is)\b(select|insert|update|delete)\b.+", "[consulta]", t)
    t = re.split(r"Columnas( disponibles)?:", t)[0].strip(" .")
    return t[:n]


def clasificar(exc, texto=""):
    """Categoría de un fallo total a partir de la excepción (o, si no se tiene, del traceback)."""
    nombre = type(exc).__name__ if exc is not None else ""
    modulo = type(exc).__module__ if exc is not None else ""
    msg = str(exc) if exc is not None else ""
    tb = texto or ""
    ultima = tb.strip().splitlines()[-1] if tb.strip() else ""
    if not nombre and ultima:
        nombre = ultima.split(":", 1)[0].rsplit(".", 1)[-1]
        msg = ultima.split(":", 1)[1] if ":" in ultima else ""
    low = (msg + " " + ultima).lower()

    if nombre == "SofinetError" or "sofinet" in modulo:
        return "CONEXION_SOFINET"
    if "psycopg" in modulo or "psycopg" in tb or "gobs_pg.py" in tb:
        return "CONEXION_GOBS"
    if nombre in ("BadZipFile", "UnicodeDecodeError", "InvalidFileException", "XLRDError") or \
            "excel file format" in low or "file is not a zip" in low or "not a valid" in low:
        return "ARCHIVO_INCORRECTO"
    if nombre in ("EmptyDataError", "ParserError"):
        return "ESTRUCTURA_INVALIDA"
    if nombre == "KeyError" or "columna" in low or "column" in low:
        return "COLUMNAS_FALTANTES"
    if modulo.startswith("django.db") or modulo.startswith("MySQLdb") or \
            nombre in ("IntegrityError", "DataError", "OperationalError", "DatabaseError"):
        return "BASE_DATOS"
    if nombre == "NotImplementedError" or "proceso desconocido" in low:
        return "INTERNO"
    if nombre in ("ValueError", "TypeError", "OutOfBoundsDatetime", "InvalidOperation") and any(
            k in low for k in ("convert", "invalid literal", "out of bounds", "unconverted", "could not", "time data")):
        return "DATOS_INVALIDOS"
    return "PROCESAMIENTO_ETL"


def registrar_fallo(ejecucion, exc=None, texto=""):
    """Una incidencia crítica para una ejecución que falló por completo."""
    from etl.models import IncidenciaEjecucion as IE
    cat = clasificar(exc, texto or ejecucion.error_log)
    mensaje, accion = MENSAJES.get(cat, MENSAJES["PROCESAMIENTO_ETL"])
    if cat == "COLUMNAS_FALTANTES" and exc is not None:
        mensaje = f"{mensaje} Detalle: {_limpiar(exc)}."
    return IE.objects.create(ejecucion=ejecucion, categoria=cat, severidad="CRITICO",
                             descripcion=mensaje, accion=accion, origen="Procesamiento CuadraICA"
                             if cat in ("PROCESAMIENTO_ETL", "BASE_DATOS", "INTERNO") else "",
                             detalle_tecnico=(texto or ejecucion.error_log or "")[-6000:])


def _dec(v):
    try:
        return None if v is None else Decimal(str(round(float(v), 2)))
    except Exception:  # noqa: BLE001
        return None


def registrar_inconsistencias(ejecucion, df_enc):
    """Incidencias de los radicados procesados que no cuadran (procesos con control de cuadre)."""
    from etl.models import IncidenciaEjecucion as IE
    from etl.services import cuadre_caldas as cc
    from etl.services import origen_cuadre as oc
    if df_enc is None or "datos_extra" not in df_enc or not cc.aplica(ejecucion.proceso):
        return 0
    catalogo = oc.Catalogo(ejecucion.proceso.municipio)
    nuevas = []
    for _, enc in df_enc.iterrows():
        extra = enc["datos_extra"] if isinstance(enc["datos_extra"], dict) else {}
        c = extra.get("cuadre") or {}
        if not c or c.get("estado") == cc.CUADRADO:
            continue
        for x in oc.diagnosticar(extra, catalogo):
            cat, sev = _POR_ORIGEN.get(x["origen"], ("CONCILIACION", "ADVERTENCIA"))
            if x["origen"] == "PENDIENTE" and x.get("ciiu"):
                cat = "CIIU_NO_HOMOLOGADO"
            nuevas.append(IE(
                ejecucion=ejecucion, categoria=cat, severidad=sev,
                radicado=str(enc["consecutivo_cxc"]), vigencia=str(extra.get("ano") or "")[:10],
                periodo=str(extra.get("periodo") or "")[:20], ciiu=(x.get("ciiu") or "")[:10],
                campo=x.get("campo", "")[:80], valor_recibido=_dec(x.get("valor")),
                valor_esperado=_dec(c.get("esperado")), diferencia=_dec(c.get("diferencia")),
                descripcion=x["causa"], origen=x["origen_txt"], accion=x["accion"],
                detalle_tecnico=" | ".join(c.get("motivos") or [])[:2000] if x["origen"] == "PROCESAMIENTO" else ""))
    IE.objects.bulk_create(nuevas, batch_size=500)
    return len(nuevas)


def resultado(ejecucion):
    """Estado del resultado (uno de RESULTADOS), coherente con las incidencias guardadas.
    Los registros existentes que se actualizan no son errores."""
    if ejecucion.estado in ("PENDIENTE", "EJECUTANDO"):
        return EN_CURSO
    if ejecucion.estado == "ERROR":
        return FALLIDO
    if (ejecucion.filas_rechazadas or 0) > 0:
        return PARCIAL
    sev = set(ejecucion.incidencias.values_list("severidad", flat=True).distinct())
    if "CRITICO" in sev:
        return PEND_VALIDACION
    if sev:
        return ADVERTENCIAS
    if not ejecucion.registros_nuevos:
        return SIN_NUEVOS
    return OK


def resumen_incidencias(ejecucion):
    """[(categoria, nombre, incidencias, radicados, valor)] ordenado por cantidad."""
    from django.db.models import Count, Sum
    from etl.models import IncidenciaEjecucion as IE
    nombres = dict(IE.CATEGORIAS)
    filas = (ejecucion.incidencias.values("categoria")
             .annotate(n=Count("id"), radicados=Count("radicado", distinct=True), valor=Sum("valor_recibido"))
             .order_by("-n"))
    return [{"categoria": f["categoria"], "nombre": nombres.get(f["categoria"], f["categoria"]),
             "n": f["n"], "radicados": f["radicados"], "valor": f["valor"],
             "solucion": SOLUCIONES.get(f["categoria"], "")} for f in filas]


def conteos(ejecucion):
    """Registros de la ejecución: recibidos, procesados, nuevos, existentes actualizados,
    rechazados y radicados con inconsistencias."""
    r = ejecucion.resumen or {}
    procesados = ejecucion.filas_procesadas if ejecucion.filas_procesadas is not None else r.get("encabezados")
    return {
        "recibidos": ejecucion.filas_recibidas if ejecucion.filas_recibidas is not None else procesados,
        "procesados": procesados or 0,
        "nuevos": ejecucion.registros_nuevos,
        "duplicados": ejecucion.registros_duplicados,
        "rechazados": ejecucion.filas_rechazadas or 0,
        "con_inconsistencias": ejecucion.incidencias.exclude(radicado="").values("radicado").distinct().count(),
        "errores": ejecucion.incidencias.count(),
    }


def corregidas(ejecucion):
    """Radicados de esta ejecución cuya inconsistencia ya no aparece en una ejecución posterior
    del mismo proceso que volvió a procesarlos."""
    from etl.models import EncabezadoCXC
    from etl.services import cuadre_caldas as cc
    rads = set(ejecucion.incidencias.exclude(radicado="").values_list("radicado", flat=True))
    if not rads:
        return set()
    posteriores = ejecucion.proceso.ejecuciones.filter(id__gt=ejecucion.id, estado="COMPLETADO")
    if not posteriores.exists():
        return set()
    from etl.models import IncidenciaEjecucion as IE
    siguen = set(IE.objects.filter(ejecucion__in=posteriores, radicado__in=rads).values_list("radicado", flat=True))
    hoy_ok = set(EncabezadoCXC.objects.filter(proceso=ejecucion.proceso, consecutivo_cxc__in=rads,
                                              datos_extra__cuadre__estado=cc.CUADRADO)
                 .values_list("consecutivo_cxc", flat=True))
    return hoy_ok - siguen


def nombre_archivo(ejecucion):
    m = re.sub(r"\W+", "", ejecucion.proceso.municipio.codigo.upper())
    p = re.sub(r"\W+", "", ejecucion.proceso.codigo.upper())
    return f"REPORTE_ERRORES_{m}_{p}_{ejecucion.fecha_inicio:%Y%m%d_%H%M}_{ejecucion.pk}.xlsx"


def excel(ejecucion):
    """Libro con tres hojas: Resumen de ejecución, Detalle de errores, Diagnóstico."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    AZUL, AZUL2, TINTA, GRIS = "0B43F7", "1B3A6B", "1A1F36", "F3F5F9"
    linea = Side(style="thin", color="D9DEE8")
    borde = Border(bottom=linea)
    f_tit = Font(name="Calibri", size=16, bold=True, color=AZUL2)
    f_sub = Font(name="Calibri", size=10, color="5A6275")
    f_head = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    f_lbl = Font(name="Calibri", size=10, bold=True, color=TINTA)
    fill_head = PatternFill("solid", fgColor=AZUL)
    fill_lbl = PatternFill("solid", fgColor=GRIS)
    moneda = '"$" #,##0;[Red]-"$" #,##0'

    e = ejecucion
    est = resultado(e)
    cnt = conteos(e)
    cats = resumen_incidencias(e)
    hechas = corregidas(e)

    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen de ejecución"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "GOBS · Cuadra ICA"
    ws["A1"].font = Font(name="Calibri", size=10, bold=True, color=AZUL)
    ws["A2"] = "Reporte de errores de procesamiento"
    ws["A2"].font = f_tit
    ws["A3"] = f"{e.proceso.municipio.nombre} · {e.proceso.nombre} · ejecución #{e.pk}"
    ws["A3"].font = f_sub
    filas = [
        ("Municipio", e.proceso.municipio.nombre),
        ("Proceso", e.proceso.nombre),
        ("Usuario", e.usuario.username + (" (automático)" if e.automatico else "")),
        ("Fecha y hora", e.fecha_inicio.strftime("%d/%m/%Y %H:%M")),
        ("Fuente de información", {"GOBS": "GOBS (PostgreSQL)", "ARCHIVO": "Archivo cargado", "MIXTO": "GOBS y archivo"}
         .get(e.origen, e.origen or "No registrada")),
        ("Duración", f"{e.duracion_ms / 1000:.1f} s" if e.duracion_ms else "—"),
        ("Resultado", RESULTADOS[est]),
        ("Identificador de ejecución", str(e.uuid or e.pk)),
        (None, None),
        ("Registros recibidos", cnt["recibidos"]),
        ("Procesados", cnt["procesados"]),
        ("Nuevos", cnt["nuevos"]),
        ("Existentes actualizados (no son error)", cnt["duplicados"]),
        ("Rechazados", cnt["rechazados"]),
        ("Radicados con inconsistencias", cnt["con_inconsistencias"]),
        ("Errores e inconsistencias", cnt["errores"]),
        ("Corregidos en un procesamiento posterior", len(hechas)),
    ]
    r = 5
    for k, v in filas:
        if k is None:
            r += 1
            continue
        ws.cell(r, 1, k).font = f_lbl
        ws.cell(r, 1).fill = fill_lbl
        c = ws.cell(r, 2, v)
        c.alignment = Alignment(horizontal="left")
        ws.cell(r, 1).border = ws.cell(r, 2).border = borde
        r += 1
    r += 1
    ws.cell(r, 1, "Resumen de errores").font = Font(name="Calibri", size=12, bold=True, color=AZUL2)
    r += 1
    for i, h in enumerate(["Tipo de error", "Cantidad"], 1):
        ws.cell(r, i, h).font = f_head
        ws.cell(r, i).fill = fill_head
    for c in cats:
        r += 1
        ws.cell(r, 1, c["nombre"]).border = borde
        ws.cell(r, 2, c["n"]).border = borde
    if not cats:
        ws.cell(r + 1, 1, "Sin errores ni inconsistencias.")
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 48

    # Detalle
    wd = wb.create_sheet("Detalle de errores")
    cab = ["Fila de origen", "Radicado", "Vigencia", "Periodo", "Concepto tributario", "Código CIIU",
           "Campo afectado", "Valor recibido", "Valor esperado", "Diferencia", "Tipo de error", "Severidad",
           "Descripción", "Origen de la inconsistencia", "Acción recomendada", "Corregida después"]
    wd.append(cab)
    for i in range(1, len(cab) + 1):
        wd.cell(1, i).font = f_head
        wd.cell(1, i).fill = fill_head
        wd.cell(1, i).alignment = Alignment(vertical="center", wrap_text=True)
    for x in e.incidencias.all().iterator():
        wd.append([x.fila_origen, x.radicado or None, x.vigencia or None, x.periodo or None, x.concepto or None,
                   x.ciiu or None, x.campo or None,
                   float(x.valor_recibido) if x.valor_recibido is not None else None,
                   float(x.valor_esperado) if x.valor_esperado is not None else None,
                   float(x.diferencia) if x.diferencia is not None else None,
                   x.get_categoria_display(), x.get_severidad_display(), x.descripcion, x.origen or None, x.accion,
                   "Sí" if x.radicado in hechas else "No"])
    for col in ("H", "I", "J"):
        for c in wd[col][1:]:
            c.number_format = moneda
    anchos = [9, 11, 9, 9, 14, 11, 16, 15, 15, 15, 26, 11, 70, 24, 60, 11]
    for i, w in enumerate(anchos, 1):
        wd.column_dimensions[get_column_letter(i)].width = w
    for row in wd.iter_rows(min_row=2, min_col=13, max_col=15):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    wd.freeze_panes = "C2"
    wd.auto_filter.ref = f"A1:{get_column_letter(len(cab))}{max(wd.max_row, 1)}"

    # Diagnóstico
    wg = wb.create_sheet("Diagnóstico")
    wg.sheet_view.showGridLines = False
    cab = ["Categoría", "Incidencias", "Radicados afectados", "Valor asociado", "Posibles soluciones"]
    wg.append(cab)
    for i in range(1, len(cab) + 1):
        wg.cell(1, i).font = f_head
        wg.cell(1, i).fill = fill_head
    for c in cats:
        wg.append([c["nombre"], c["n"], c["radicados"], float(c["valor"]) if c["valor"] is not None else None,
                   c["solucion"]])
    for c in wg["D"][1:]:
        c.number_format = moneda
    fila = wg.max_row + 2
    wg.cell(fila, 1, "Validaciones pendientes").font = Font(name="Calibri", size=12, bold=True, color=AZUL2)
    pend = [
        "Las inconsistencias de declaración se confirman contra la declaración original en GOBS antes de atribuirlas.",
        "Los conceptos SAIMYR sin código y las reglas tributarias pendientes requieren decisión del municipio.",
        "El valor asociado es el valor recibido en la fuente para el dato afectado; no es un valor a cobrar.",
    ]
    for p in pend:
        fila += 1
        wg.cell(fila, 1, "• " + p)
    for i, w in enumerate([34, 12, 18, 16, 90], 1):
        wg.column_dimensions[get_column_letter(i)].width = w
    for row in wg.iter_rows(min_row=2, min_col=5, max_col=5):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    buf = io.BytesIO()
    wb.save(buf)
    return nombre_archivo(e), buf.getvalue()
