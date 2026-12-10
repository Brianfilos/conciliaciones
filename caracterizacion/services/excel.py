"""
Informe Excel configurable de la caracterización empresarial.

Modos:
  valores    → solo valores y tablas
  graficos   → valores + gráficos nativos de Excel (editables)
  dinamicas  → valores + tablas dinámicas nativas (ver pivot.py)
  completo   → valores + gráficos + tablas dinámicas

Los números salen del mismo motor que el tablero (motor.calcular / motor.filas_filtradas), con los
mismos filtros: lo que se ve en pantalla es lo que queda en el archivo.

Seguridad:
- Textos que empiezan por = + - @ tab o retorno se guardan como texto con apóstrofo inicial
  (sin fórmulas). Los números negativos legítimos siguen siendo números.
- Documento completo, ingresos y barrio solo con el permiso «sensibles»; si no, el documento sale
  enmascarado y esas columnas no se incluyen.
- Sin macros, sin enlaces externos, sin fórmulas calculadas en el archivo.
"""
import io
from collections import defaultdict
from datetime import date, datetime

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.chart import BarChart, DoughnutChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from caracterizacion import metodologia
from caracterizacion.models import ClasificacionComercial

from . import motor, pivot

MODOS = {"valores": "Solo valores y tablas", "graficos": "Valores y gráficos",
         "dinamicas": "Valores y tablas dinámicas", "completo": "Informe completo (valores, gráficos y tablas dinámicas)"}
HOJAS = [("resumen", "Resumen ejecutivo"), ("detalle", "Base detallada"), ("actividad", "Reporte por actividad económica"),
         ("gastronomia", "Reporte gastronómico"), ("comercial", "Grandes superficies, cadenas y gran formato"),
         ("tamano", "Segmentación empresarial estimada (ICA)"), ("calidad", "Calidad de datos"), ("metodologia", "Metodología")]
MAX_FILAS = 200_000

AZUL, AZUL2, GRIS = "1B3A6B", "2D6A9F", "F1F5F9"
PALETA = ["1B3A6B", "2D6A9F", "5B8FC7", "8FB3DD", "C3D6EE", "EB6834", "F4A27C"]
F_TITULO = Font(name="Calibri", size=14, bold=True, color=AZUL)
F_SUB = Font(name="Calibri", size=10, color="475569")
F_HEAD = Font(name="Calibri", bold=True, color="FFFFFF")
FILL_HEAD = PatternFill("solid", fgColor=AZUL)
FILL_SUAVE = PatternFill("solid", fgColor=GRIS)
BORDE = Border(bottom=Side(style="thin", color="CBD2DC"))
FMT_PESOS = '"$" #,##0;[Red]-"$" #,##0'
FMT_ENTERO = "#,##0"
FMT_PCT = "0.0%"
NO_DISP = "Información no disponible"
_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")


def seguro(v):
    """Neutraliza la inyección de fórmulas en textos; deja números y fechas intactos."""
    if isinstance(v, str):
        v = v.replace("\x00", "")
        if v.startswith(_PELIGROSOS):
            return "'" + v
    return v


def _celda(ws, fila, col, valor, fmt=None, font=None, fill=None):
    c = ws.cell(row=fila, column=col, value=seguro(valor))
    if isinstance(c.value, str):
        c.data_type = "s"
    if fmt:
        c.number_format = fmt
    if font:
        c.font = font
    if fill:
        c.fill = fill
    return c


def _anchos(ws, anchos):
    for i, w in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _encabezado(ws, titulo, ctx, fila=1):
    _celda(ws, fila, 1, titulo, font=F_TITULO)
    _celda(ws, fila + 1, 1, f"{ctx['municipio']} · corte {ctx['fecha_corte']} · fuente {ctx['fuente']} · "
                            f"generado {ctx['generado']}", font=F_SUB)
    return fila + 3


def _tabla(ws, fila, col, encabezados, filas, nombre=None, formatos=None, estructurada=False, total=None):
    """Escribe una tabla; con `estructurada` crea una tabla de Excel (autofiltro y estilo)."""
    formatos = formatos or {}
    for j, h in enumerate(encabezados):
        c = _celda(ws, fila, col + j, h, font=F_HEAD, fill=FILL_HEAD)
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for i, f in enumerate(filas, start=1):
        for j, v in enumerate(f):
            c = _celda(ws, fila + i, col + j, v, fmt=formatos.get(j))
            if isinstance(v, (date, datetime)):
                c.number_format = "dd/mm/yyyy"
    ultima = fila + len(filas)
    if total:
        ultima += 1
        for j, v in enumerate(total):
            _celda(ws, ultima, col + j, v, fmt=formatos.get(j), font=Font(bold=True), fill=FILL_SUAVE)
    if estructurada and filas and nombre:
        ref = f"{get_column_letter(col)}{fila}:{get_column_letter(col + len(encabezados) - 1)}{fila + len(filas)}"
        t = Table(displayName=nombre, ref=ref)
        t.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(t)
    return ultima


def _grafico_barras(ws, titulo, cat_ref, val_ref, ancla, horizontal=True, eje="Cantidad", alto=9, ancho=18,
                    apilado=False, series_desde_fila=False):
    g = BarChart()
    g.type = "bar" if horizontal else "col"
    g.title = titulo
    g.style = 10
    g.y_axis.title = eje
    g.y_axis.numFmt = FMT_ENTERO
    g.y_axis.majorGridlines = None
    g.legend = None if not apilado else g.legend
    g.add_data(val_ref, titles_from_data=True)
    g.set_categories(cat_ref)
    if apilado:
        g.grouping = "stacked"
        g.overlap = 100
    for i, s in enumerate(g.series):
        s.graphicalProperties.solidFill = PALETA[i % len(PALETA)]
        s.graphicalProperties.line.solidFill = PALETA[i % len(PALETA)]
    g.dataLabels = DataLabelList()
    g.dataLabels.showVal = True
    if horizontal:
        g.x_axis.scaling.orientation = "maxMin"     # el mayor arriba
    g.height, g.width = alto, ancho
    ws.add_chart(g, ancla)
    return g


def _ctx(corte):
    return {"municipio": corte.municipio.nombre, "fecha_corte": corte.fecha_corte.strftime("%d/%m/%Y"),
            "fuente": "GOBS (registro tributario municipal)" if corte.fuente == "GOBS" else corte.fuente,
            "generado": timezone.localtime().strftime("%d/%m/%Y %H:%M"), "version": corte.version_reglas,
            "datos_al": timezone.localtime(corte.datos_al).strftime("%d/%m/%Y %H:%M") if corte.datos_al else "sin dato"}


def _filtros_txt(filtros, unidad):
    partes = [f"{k}={v}" for k, v in filtros.items() if v and k != "q"]
    if filtros.get("q"):
        partes.append("búsqueda de texto aplicada")
    return f"Unidad: {motor.UNIDADES.get(unidad, unidad)}. Filtros: " + (", ".join(partes) or "ninguno")


def generar(corte, filtros, unidad, hojas, modo, sensibles=False, con_detalle=False):
    """Devuelve (bytes del .xlsx, registros exportados, hojas generadas)."""
    modo = modo if modo in MODOS else "valores"
    con_graficos = modo in ("graficos", "completo")
    con_dinamicas = modo in ("dinamicas", "completo")
    hojas = [h for h, _ in HOJAS if h in set(hojas)] or ["resumen"]
    if "detalle" in hojas and not con_detalle:
        hojas.remove("detalle")
    datos = motor.calcular(corte, filtros, unidad)
    filas = motor.filas_filtradas(corte, filtros)
    if len(filas) > MAX_FILAS:
        raise ValueError(f"El informe supera {MAX_FILAS:,} registros. Aplique más filtros.")
    ctx = _ctx(corte)
    k, d = datos["kpi"], datos["dist"]
    wb = Workbook()
    wb.remove(wb.active)
    generadas = []
    tablas_dinamicas = []

    def nv(v):
        return NO_DISP if v is None else v

    # 01 Resumen
    if "resumen" in hojas:
        ws = wb.create_sheet("01_Resumen")
        generadas.append(ws.title)
        f = _encabezado(ws, "Caracterización empresarial y comercial del municipio", ctx)
        info = [("Municipio", ctx["municipio"]), ("Fecha de corte", corte.fecha_corte),
                ("Datos cargados en GOBS al", ctx["datos_al"]), ("Fuente", ctx["fuente"]),
                ("Vigencia de ingresos (tamaño)", "Último año gravable completo declarado"),
                ("Fecha de generación", ctx["generado"]), ("Versión de reglas", ctx["version"]),
                ("Filtros aplicados", _filtros_txt(filtros, unidad))]
        for i, (a, b) in enumerate(info):
            _celda(ws, f + i, 1, a, font=Font(bold=True))
            c = _celda(ws, f + i, 2, b)
            if isinstance(b, date):
                c.number_format = "dd/mm/yyyy"
        f += len(info) + 1
        kp = [
            ("Contribuyentes registrados", k["contribuyentes_registrados"], "Contribuyentes (documento único)"),
            ("Contribuyentes activos (estimado)", k["contribuyentes_activos"], "Contribuyentes"),
            ("Registros tributarios", k["registros"], "Registros"),
            ("Registros activos (estimado)", k["registros_activos"], "Registros"),
            ("Establecimientos identificados", k["establecimientos"], "Establecimientos"),
            ("Establecimientos activos (estimado)", k["establecimientos_activos"], "Establecimientos"),
            ("Activos confirmados", k["activos_confirmados"], "—"),
            ("Establecimientos gastronómicos activos", k["gastro_establecimientos"], "Establecimientos"),
            ("Contribuyentes gastronómicos activos", k["gastro_contribuyentes"], "Contribuyentes"),
            ("Grandes superficies confirmadas", k["comercial_gran_superficie"], "Empresas"),
            ("Cadenas comerciales confirmadas", k["comercial_cadena"], "Empresas"),
            ("Comercios de gran formato confirmados", k["comercial_gran_formato"], "Empresas"),
            ("Candidatas sugeridas por el sistema (no confirmadas)", k["comercial_candidatos"], "Empresas"),
            ("Propuestas pendientes de validación", k["comercial_pendientes"], "Empresas"),
            ("Clasificaciones rechazadas", k["comercial_rechazadas"], "Empresas"),
            ("Comercio activo sin información suficiente para evaluar", k["comercial_sin_info"], "Empresas"),
            ("Micro (segmentación estimada según ICA)", k["tamano_micro"], "Contribuyentes activos"),
            ("Pequeñas (segmentación estimada según ICA)", k["tamano_pequena"], "Contribuyentes activos"),
            ("Medianas (segmentación estimada según ICA)", k["tamano_mediana"], "Contribuyentes activos"),
            ("Grandes (segmentación estimada según ICA)", k["tamano_grande"], "Contribuyentes activos"),
            ("Contribuyentes sin información suficiente para tamaño", k["tamano_sin_info"], "Contribuyentes activos"),
            ("Registros sin actividad económica", k["sin_actividad"], "Registros"),
        ]
        f = _tabla(ws, f, 1, ["Indicador", "Valor", "Unidad"], [(a, nv(b), c) for a, b, c in kp],
                   formatos={1: FMT_ENTERO}) + 2
        _celda(ws, f, 1, "Advertencias", font=Font(bold=True, color="B45309"))
        avisos = ["Los estados son estimados con el último trámite del RIT; GOBS no verifica funcionamiento.",
                  "El tamaño es una estimación con ingresos de la declaración de ICA (renglón 8, incluye ingresos "
                  "extraordinarios): no es una certificación legal de tamaño empresarial.",
                  "Grandes superficies, cadenas y gran formato: solo cuentan las clasificaciones confirmadas por un "
                  "usuario autorizado. Los candidatos están pendientes de validación."]
        cob = datos["disponibilidad"]
        for var, txt in (("ciiu", "actividad económica"), ("estado", "estado"), ("ingresos", "ingresos")):
            if cob.get(var, 0) < 60:
                avisos.append(f"Cobertura baja de {txt}: {cob.get(var, 0)} % de los registros.")
        for i, a in enumerate(avisos, start=1):
            _celda(ws, f + i, 1, f"• {a}")
        _anchos(ws, [62, 24, 26])
        if con_graficos and d["estado"]:
            g0 = f + len(avisos) + 3
            _tabla(ws, g0, 5, ["Estado", "Cantidad"], [(x["etiqueta"], x["n"]) for x in d["estado"]],
                   formatos={1: FMT_ENTERO})
            _grafico_barras(ws, f"{motor.UNIDADES[unidad]} por estado",
                            Reference(ws, min_col=5, min_row=g0 + 1, max_row=g0 + len(d["estado"])),
                            Reference(ws, min_col=6, min_row=g0, max_row=g0 + len(d["estado"])), "E4")

    # 02 Base detallada
    if "detalle" in hojas:
        ws = wb.create_sheet("02_Base_Detallada")
        generadas.append(ws.title)
        cols = [(c, n) for c, n, s in motor.COLUMNAS if sensibles or not s or c == "documento"]
        encabezados = [n for _, n in cols] + ["Municipio", "Fuente", "Fecha de corte"]
        cuerpo = []
        for fdet in (motor.fila_detalle(x, sensibles) for x in filas):
            cuerpo.append([fdet[c] for c, _ in cols] + [ctx["municipio"], ctx["fuente"], corte.fecha_corte])
        formatos = {}
        for j, (c, _) in enumerate(cols):
            if c in ("ingresos_totales", "ingresos_municipio"):
                formatos[j] = FMT_PESOS
            elif c in ("documento", "ciiu_principal", "id_registro"):
                formatos[j] = "@"
            elif c in ("sedes", "ano_ingresos"):
                formatos[j] = "0"
        _tabla(ws, 1, 1, encabezados, cuerpo, nombre="BaseDetallada", formatos=formatos, estructurada=True)
        ws.freeze_panes = "C2"
        _anchos(ws, [14, 14, 40, 30, 16, 20, 14, 26, 40, 14, 14, 10, 50, 14, 24, 40, 28, 24, 24, 22, 32, 12, 20, 20,
                     20, 10, 16, 26, 14])

    # 03 Actividad CIIU
    if "actividad" in hojas and d["actividad_completa"]:
        ws = wb.create_sheet("03_Actividad_CIIU")
        generadas.append(ws.title)
        f = _encabezado(ws, f"{motor.UNIDADES[unidad]} por actividad económica", ctx)
        filas_t = []
        for x in d["actividad_completa"]:
            cod = x["clave"] if x["clave"] not in ("SIN", "_OTRAS") else ""
            desc = x["etiqueta"].split(" · ", 1)[1] if " · " in x["etiqueta"] else x["etiqueta"]
            sec = motor.ciiu_mod.seccion(cod) if cod else None
            filas_t.append([cod, desc, motor.ciiu_mod.NOMBRES_SECCION.get(sec, "") if sec else "", x["n"], x["pct"] / 100])
        total_u = motor.contar([x for x in filas], unidad)
        fin = _tabla(ws, f, 1, ["Código CIIU", "Actividad económica", "Sector (sección CIIU)", "Cantidad", "Participación"],
                     filas_t, formatos={0: "@", 3: FMT_ENTERO, 4: FMT_PCT}, nombre="TablaActividad", estructurada=True)
        _celda(ws, fin + 1, 1, f"Total de {motor.UNIDADES[unidad].lower()} distintos: {total_u:,}".replace(",", "."),
               font=Font(bold=True))
        if datos["filtros"].get("alcance") == "cualquiera":
            _celda(ws, fin + 2, 1, "Cuenta cada unidad en todas sus actividades: las participaciones no suman 100 %.",
                   font=F_SUB)
        _anchos(ws, [12, 70, 44, 12, 14])
        if con_graficos:
            n = min(10, len(filas_t))
            _grafico_barras(ws, "Actividades con más unidades (top 10)",
                            Reference(ws, min_col=2, min_row=f + 1, max_row=f + n),
                            Reference(ws, min_col=4, min_row=f, max_row=f + n), "G4", alto=11, ancho=22)

    # 04 Gastronomía
    if "gastronomia" in hojas and d["gastro"]:
        ws = wb.create_sheet("04_Gastronomia")
        generadas.append(ws.title)
        f = _encabezado(ws, "Establecimientos gastronómicos" + (" — PRELIMINAR" if datos.get("gastro_preliminar") else ""), ctx)
        if datos.get("gastro_preliminar"):
            _celda(ws, f - 1, 1, "Resultado preliminar: el catálogo CIIU gastronómico está propuesto y pendiente de "
                                 "validación institucional.", font=F_SUB)
        total_g = sum(x["n"] for x in d["gastro"])
        fin = _tabla(ws, f, 1, ["Categoría gastronómica", "Cantidad", "Participación"],
                     [(x["etiqueta"], x["n"], x["n"] / total_g if total_g else 0) for x in d["gastro"]],
                     formatos={1: FMT_ENTERO, 2: FMT_PCT}, total=("Total", total_g, 1 if total_g else 0))
        resumen_g = [("Establecimientos gastronómicos activos", nv(k["gastro_establecimientos"])),
                     ("Contribuyentes gastronómicos activos", nv(k["gastro_contribuyentes"])),
                     ("Participación en los establecimientos activos",
                      (k["gastro_establecimientos"] / k["establecimientos_activos"])
                      if k["gastro_establecimientos"] and k["establecimientos_activos"] else NO_DISP)]
        _tabla(ws, fin + 2, 1, ["Indicador", "Valor"], resumen_g, formatos={1: FMT_ENTERO})
        ws.cell(row=fin + 5, column=2).number_format = FMT_PCT
        _anchos(ws, [52, 16, 14])
        if con_graficos:
            g = DoughnutChart()
            g.title = "Distribución gastronómica"
            g.add_data(Reference(ws, min_col=2, min_row=f, max_row=f + len(d["gastro"])), titles_from_data=True)
            g.set_categories(Reference(ws, min_col=1, min_row=f + 1, max_row=f + len(d["gastro"])))
            g.dataLabels = DataLabelList()
            g.dataLabels.showPercent = True
            g.height, g.width = 9, 14
            ws.add_chart(g, "E4")

    # 05 Grandes superficies, cadenas, gran formato
    if "comercial" in hojas:
        ws = wb.create_sheet("05_Grandes_Superficies")
        generadas.append(ws.title)
        f = _encabezado(ws, "Grandes superficies, cadenas comerciales y comercio de gran formato", ctx)
        fin = _tabla(ws, f, 1, ["Categoría", "Empresas confirmadas", "Establecimientos confirmados",
                                "Candidatas (sugeridas por el sistema)", "Propuestas pendientes de validación",
                                "Rechazadas"],
                     [(x["etiqueta"], x["confirmadas_empresas"], x["confirmados_establecimientos"], x["candidatos_empresas"],
                       x["pendientes_empresas"], x["rechazadas_empresas"]) for x in d["comercial"]],
                     formatos={1: FMT_ENTERO, 2: FMT_ENTERO, 3: FMT_ENTERO, 4: FMT_ENTERO, 5: FMT_ENTERO},
                     total=("Total consolidado (sin contar dos veces la misma empresa)", k["comercial_total"], "",
                            NO_DISP if k["comercial_candidatos"] is None else k["comercial_candidatos"], k["comercial_pendientes"], k["comercial_rechazadas"]))
        _celda(ws, fin + 2, 1, "Empresas y establecimientos se cuentan por separado. Solo «confirmadas» son resultado: "
                               "las candidatas y las propuestas pendientes no son definitivas.", font=F_SUB)
        _celda(ws, fin + 3, 1, f"Comercio activo sin información suficiente para evaluar (sin ingresos o sin actividad): "
                               f"{NO_DISP if k['comercial_sin_info'] is None else k['comercial_sin_info']} empresas.", font=F_SUB)
        _anchos(ws, [60, 20, 26, 30, 30, 14])

    # 06 Tamaño empresarial
    cruce = d.get("tamano_sector")
    if "tamano" in hojas and d["tamano"]:
        ws = wb.create_sheet("06_Tamano_Empresarial")
        generadas.append(ws.title)
        f = _encabezado(ws, "Segmentación empresarial estimada según ingresos declarados en ICA — contribuyentes activos (no es tamaño oficial)", ctx)
        total_t = sum(x["n"] for x in d["tamano"])
        fin = _tabla(ws, f, 1, ["Tamaño", "Contribuyentes", "Participación"],
                     [(x["etiqueta"], x["n"], x["n"] / total_t if total_t else 0) for x in d["tamano"]],
                     formatos={1: FMT_ENTERO, 2: FMT_PCT}, total=("Total", total_t, 1 if total_t else 0))
        f2 = fin + 3
        if cruce:
            _celda(ws, f2 - 1, 1, "Tamaño por sector (Decreto 957 de 2019)", font=Font(bold=True))
            filas_c = [[cruce["etiquetas_filas"][i]] + cruce["celdas"][i] for i in range(len(cruce["filas"]))]
            totales = ["Total"] + [sum(r[j + 1] for r in filas_c) for j in range(len(cruce["cols"]))]
            _tabla(ws, f2, 1, ["Tamaño"] + cruce["etiquetas_cols"], filas_c,
                   formatos={j + 1: FMT_ENTERO for j in range(len(cruce["cols"]))}, total=totales)
        _celda(ws, f2 + 9, 1, "Estimación con ingresos declarados en el ICA (renglón 8). No es una certificación de "
                              "tamaño empresarial.", font=F_SUB)
        _anchos(ws, [34, 16, 16, 16, 16])
        if con_graficos:
            _grafico_barras(ws, "Contribuyentes por segmento estimado (ICA)",
                            Reference(ws, min_col=1, min_row=f + 1, max_row=f + len(d["tamano"])),
                            Reference(ws, min_col=2, min_row=f, max_row=f + len(d["tamano"])), "G4",
                            horizontal=False)
            if cruce and cruce["cols"]:
                g = BarChart()
                g.type, g.grouping, g.overlap = "col", "stacked", 100
                g.title = "Tamaño por sector"
                g.add_data(Reference(ws, min_col=2, max_col=1 + len(cruce["cols"]), min_row=f2,
                                     max_row=f2 + len(cruce["filas"])), titles_from_data=True)
                g.set_categories(Reference(ws, min_col=1, min_row=f2 + 1, max_row=f2 + len(cruce["filas"])))
                for i, s in enumerate(g.series):
                    s.graphicalProperties.solidFill = PALETA[i % len(PALETA)]
                g.height, g.width = 9, 18
                ws.add_chart(g, "G24")

    # 07 Tablas dinámicas (bases deduplicadas por unidad de análisis)
    if con_dinamicas and filas:
        _bases_y_dinamicas(wb, filas, unidad, ctx, tablas_dinamicas, generadas)

    # 09 Calidad
    if "calidad" in hojas:
        ws = wb.create_sheet("09_Calidad_Datos")
        generadas.append(ws.title)
        f = _encabezado(ws, "Calidad de la información", ctx)
        fin = _tabla(ws, f, 1, ["Control", "Valor"],
                     [(x["nombre"], NO_DISP if x["valor"] is None else x["valor"]) for x in datos["calidad"]["items"]],
                     formatos={1: FMT_ENTERO})
        nombres = {"documento": "Documento", "estado": "Estado (trámite RIT)", "posee_establecimiento":
                   "Establecimiento de comercio", "ciiu": "Actividad económica", "ingresos": "Ingresos (ICA anual)",
                   "fecha_inicio": "Fecha de inicio", "naturaleza": "Naturaleza jurídica", "barrio": "Barrio",
                   "sedes": "Sedes"}
        cob = [(nombres.get(a, a), b / 100) for a, b in datos["calidad"]["cobertura"].items() if a != "registros"]
        _tabla(ws, fin + 2, 1, ["Variable", "Cobertura (% de registros)"], cob, formatos={1: FMT_PCT})
        _anchos(ws, [80, 26])

    # 10 Metodología
    if "metodologia" in hojas:
        ws = wb.create_sheet("10_Metodologia")
        generadas.append(ws.title)
        f = _encabezado(ws, "Metodología", ctx)
        _celda(ws, f, 1, "Preguntas que responde", font=Font(bold=True))
        for i, (_, p) in enumerate(metodologia.PREGUNTAS, start=1):
            _celda(ws, f + i, 1, f"{i}. {p}")
        f += len(metodologia.PREGUNTAS) + 2
        for titulo, texto in metodologia.SECCIONES:
            _celda(ws, f, 1, titulo, font=Font(bold=True, color=AZUL))
            c = _celda(ws, f + 1, 1, texto)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[f + 1].height = max(30, 15 * (len(texto) // 120 + 1))
            f += 3
        _celda(ws, f, 1, "Fuentes normativas", font=Font(bold=True, color=AZUL))
        for i, (n, url) in enumerate(metodologia.FUENTES_NORMATIVAS, start=1):
            _celda(ws, f + i, 1, f"{n}: {url}")
        _celda(ws, f + len(metodologia.FUENTES_NORMATIVAS) + 2, 1, f"Versión de reglas: {ctx['version']}", font=F_SUB)
        _anchos(ws, [130])

    if not generadas:
        ws = wb.create_sheet("01_Resumen")
        _celda(ws, 1, 1, "No hay información para las hojas elegidas con estos filtros.")
        generadas.append(ws.title)

    wb.properties.creator = "CuadraICA · GOBS"
    wb.properties.title = f"Caracterización empresarial · {ctx['municipio']}"
    buf = io.BytesIO()
    wb.save(buf)
    contenido = buf.getvalue()
    if tablas_dinamicas:
        contenido = pivot.agregar(contenido, tablas_dinamicas)
    return contenido, len(filas), generadas


def _bases_y_dinamicas(wb, filas, unidad, ctx, tablas, generadas):
    """Una base por unidad de análisis (una fila = una unidad distinta) y una tabla dinámica por pregunta.
    Contar filas de una base = contar unidades distintas: no hay doble conteo."""
    def actividad(f):
        return f"{f['ciiu_principal']} · {f['ciiu_principal_desc']}" if f["ciiu_principal"] else "Sin actividad"

    def sector(f):
        return motor.ciiu_mod.NOMBRES_SECCION.get(f["seccion"], "Sin actividad") if f["seccion"] else "Sin actividad"

    vigencia = lambda f: str(f["ano_ingresos"]) if f["ano_ingresos"] else "Sin declaración"  # noqa: E731
    estado = lambda f: motor.ESTADOS.get(f["estado"], f["estado"])  # noqa: E731

    # Base por unidad elegida
    vistos, unidades = set(), []
    for f in filas:
        k = motor.llave_unidad(f, unidad)
        if k and k not in vistos:
            vistos.add(k)
            unidades.append(f)
    campos_u = ["Unidad", "Código CIIU", "Actividad económica", "Sector económico", "Estado", "Vigencia ingresos",
                "Categoría gastronómica", "Clasificación comercial", "Segmento estimado (ICA)", "Municipio"]
    filas_u = [[i + 1, f["ciiu_principal"], actividad(f), sector(f), estado(f), vigencia(f),
                f["gastro_principal"] or "No gastronómico",
                ", ".join(motor.COMERCIAL[c] for c in f["comercial"]) or (
                    "Propuesta pendiente de validación" if f["pendiente"] else
                    "Candidata (sugerida por el sistema)" if f["candidato"] else "Sin clasificación"),
                motor.TAMANOS.get(f["tamano"], ""), ctx["municipio"]] for i, f in enumerate(unidades)]
    # Base de contribuyentes (tamaño)
    contrib = motor._por_contribuyente([f for f in filas if f["estado"] == "ACTIVO"])
    campos_c = ["Contribuyente", "Segmento estimado (ICA)", "Sector Decreto 957", "Actividad económica", "Estado de clasificación",
                "Vigencia ingresos", "Municipio"]
    filas_c = [[i + 1, motor.TAMANOS.get(f["tamano"], ""), motor.SECTORES.get(f["tamano_sector"], "Sin actividad"),
                actividad(f), "Estimado (no oficial)" if f["tamano"] != "SIN_INFO" else "Sin información suficiente",
                vigencia(f), ctx["municipio"]] for i, f in enumerate(contrib)]
    # Base gastronómica (activos con cualquier actividad gastronómica)
    gastro = [f for f in unidades if f["gastro_cualquiera"] and f["estado"] == "ACTIVO"]
    campos_g = ["Unidad", "Categoría gastronómica", "Actividad económica", "Actividad gastronómica",
                "Estado", "Vigencia ingresos"]
    filas_g = [[i + 1, f["gastro_cualquiera"], actividad(f),
                "Principal" if f["gastro_principal"] else "Secundaria", estado(f), vigencia(f)]
               for i, f in enumerate(gastro)]
    # Base comercial: una fila por empresa y categoría (confirmada o candidata)
    # Las categorías se reúnen de TODAS las filas del documento (un establecimiento puede ser candidato y
    # otro no), sobre la misma población del tablero (sin anulados): así cuadra con «Comercio de gran escala».
    conf_doc, cand_doc = defaultdict(set), defaultdict(set)
    pend_doc, rech_doc = defaultdict(set), defaultdict(set)
    for f in filas:
        if f["documento"] and f["estado"] != "ANULADO":
            conf_doc[f["documento"]].update(f["comercial"])
            cand_doc[f["documento"]].update(f["candidato"])
            pend_doc[f["documento"]].update(f["pendiente"])
            rech_doc[f["documento"]].update(f["rechazada"])
    filas_k = []
    for f in motor._por_contribuyente([f for f in filas if f["estado"] != "ANULADO"]):
        d = f["documento"]
        for cat in sorted(conf_doc[d]):
            filas_k.append([motor.COMERCIAL[cat], "Confirmada", actividad(f), vigencia(f)])
        for cat in sorted(pend_doc[d] - conf_doc[d]):
            filas_k.append([motor.COMERCIAL[cat], "Propuesta pendiente de validación", actividad(f), vigencia(f)])
        for cat in sorted(rech_doc[d] - conf_doc[d]):
            filas_k.append([motor.COMERCIAL[cat], "Rechazada", actividad(f), vigencia(f)])
        for cat in sorted(cand_doc[d] - conf_doc[d] - pend_doc[d] - rech_doc[d]):
            filas_k.append([motor.COMERCIAL[cat], "Candidata (sugerida por el sistema)", actividad(f), vigencia(f)])
    filas_k = [[i + 1] + r for i, r in enumerate(filas_k)]
    campos_k = ["Empresa", "Clasificación comercial", "Estado de validación", "Actividad económica", "Vigencia ingresos"]

    def base(nombre_hoja, tabla, campos, cuerpo):
        ws = wb.create_sheet(nombre_hoja)
        generadas.append(ws.title)
        _tabla(ws, 1, 1, campos, cuerpo, nombre=tabla, estructurada=True, formatos={1: "@"} if campos[1] == "Código CIIU" else None)
        ws.freeze_panes = "A2"
        _anchos(ws, [10] + [30] * (len(campos) - 1))
        return f"A1:{get_column_letter(len(campos))}{len(cuerpo) + 1}"

    def hoja_td(nombre, titulo, nota):
        ws = wb.create_sheet(nombre)
        generadas.append(ws.title)
        ws.sheet_properties.tabColor = AZUL2
        _celda(ws, 1, 4, titulo, font=F_TITULO)
        _celda(ws, 2, 4, nota, font=F_SUB)
        _anchos(ws, [48, 18, 18])
        return ws

    especs = []
    if filas_u:
        especs.append(("07a_TD_Actividad", f"{motor.UNIDADES[unidad]} por actividad económica",
                       "Cada fila de la base es una unidad distinta. Cambie filas, columnas y filtros desde la lista de campos.",
                       "BD_Unidades", "BDUnidades", campos_u, filas_u,
                       dict(filas=["Código CIIU", "Actividad económica"], filtros=["Estado", "Sector económico",
                                                                                  "Vigencia ingresos", "Municipio"],
                            valores=[("Unidad", "Cantidad", "count", None),
                                     ("Unidad", "Participación", "count", "percentOfTotal")])))
    if filas_g:
        especs.append(("07b_TD_Gastronomia", "Establecimientos gastronómicos", "Base: unidades activas con alguna "
                       "actividad gastronómica (una fila por unidad).", "BD_Gastronomia", "BDGastronomia", campos_g,
                       filas_g, dict(filas=["Categoría gastronómica", "Actividad económica"],
                                     filtros=["Estado", "Actividad gastronómica", "Vigencia ingresos"],
                                     valores=[("Unidad", "Cantidad", "count", None)])))
    if filas_k:
        especs.append(("07c_TD_Comercial", "Grandes superficies, cadenas y gran formato", "Una fila por empresa y "
                       "categoría. Las pendientes de validación no son resultados definitivos.", "BD_Comercial",
                       "BDComercial", campos_k, filas_k,
                       dict(filas=["Clasificación comercial"], filtros=["Estado de validación", "Actividad económica",
                                                                       "Vigencia ingresos"],
                            valores=[("Empresa", "Empresas", "count", None)])))
    if filas_c:
        especs.append(("07d_TD_Tamano", "Segmentación empresarial estimada según ingresos declarados en ICA, por sector", "Base: contribuyentes activos "
                       "(una fila por documento). Estimación no oficial.", "BD_Contribuyentes", "BDContribuyentes",
                       campos_c, filas_c, dict(filas=["Segmento estimado (ICA)"], columnas=["Sector Decreto 957"],
                                               filtros=["Vigencia ingresos", "Actividad económica",
                                                        "Estado de clasificación"],
                                               valores=[("Contribuyente", "Empresas", "count", None)])))
    hojas_td = [(e, hoja_td(e[0], e[1], e[2])) for e in especs]
    for e, _ in hojas_td:
        nombre_hoja, _, _, hoja_base, tabla, campos, cuerpo, conf = e
        rango = base(hoja_base, tabla, campos, cuerpo)
        tablas.append(pivot.TablaDinamica(nombre=f"TD_{tabla[2:]}", hoja_destino=nombre_hoja, tabla_origen=tabla,
                                          hoja_origen=hoja_base, rango_origen=rango, campos=campos, **conf))
