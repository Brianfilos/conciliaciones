"""
Homologación comparativa de Caldas DYP: inconsistencias agrupadas por causa raíz, comparación
de CIIU y de conceptos con los otros municipios, y reporte Excel consolidado de soluciones.
Solo lectura. Ver CUADRAICA_Claude_Markdown/HOMOLOGACION_COMPARATIVA.md.
"""
import io
from collections import OrderedDict

from etl.services import cuadre_caldas as cc
from etl.services import origen_cuadre as oc
from etl.services import simulacion_caldas as sc

MUNICIPIOS = [("CALDAS", "Caldas"), ("ESTRELLA", "La Estrella"), ("COPACABANA", "Copacabana"),
              ("ENVIGADO", "Envigado"), ("SABANETA", "Sabaneta")]
OCC_POR_TIPO = {"INDUSTRIAL": "OCC-0048", "COMERCIAL": "OCC-0047", "SERVICIOS": "OCC-046"}

# Tratamiento de los renglones de Declare y Pague en cada procesador (leído del código y de los
# archivos CONCEPTOS de cada municipio). Envigado y Sabaneta no procesan Declare y Pague.
RENGLONES = [
    {"k": "22", "significado": "Unidades comerciales adicionales del sector financiero", "signo": "+",
     "caldas": "Sin código (homologación de Caldas no lo incluye)",
     "estrella": "Sin concepto: lo absorbe el ajuste de cierre", "copacabana": "Sin concepto: lo absorbe el ajuste de cierre",
     "propuesta": "R22"},
    {"k": "26", "significado": "Exención o exoneración sobre el impuesto", "signo": "−",
     "caldas": "Sin código", "estrella": "Sin concepto: lo absorbe el ajuste de cierre",
     "copacabana": "10166 (C), 10167 (I), 10168 (S) «EXONERACION ICA», negativo, reparto por tipo", "propuesta": "R26"},
    {"k": "27", "significado": "Retenciones practicadas", "signo": "−",
     "caldas": "OCC-993, negativo, un solo concepto", "estrella": "HDA831, negativo",
     "copacabana": "10150 / 10151 / 10152 por tipo, negativo", "propuesta": None},
    {"k": "28", "significado": "Autorretenciones", "signo": "−",
     "caldas": "OCC-209, negativo", "estrella": "HDA832 / 833 / 834 por tipo, negativo",
     "copacabana": "10140 / 10139 / 10141 por tipo, negativo", "propuesta": None},
    {"k": "29", "significado": "Anticipo liquidado el año anterior", "signo": "−",
     "caldas": "Sin código", "estrella": "HDA835 (I), HDA836 (C), HDA837 (S), negativo, reparto por tipo",
     "copacabana": "10137 (I), 10136ANT (C), 10138 (S), negativo, reparto por tipo", "propuesta": "R29"},
    {"k": "30", "significado": "Anticipo del año siguiente", "signo": "+",
     "caldas": "Sin código", "estrella": "Sin concepto: lo absorbe el ajuste de cierre",
     "copacabana": "Sin concepto: lo absorbe el ajuste de cierre", "propuesta": "R30"},
    {"k": "32", "significado": "Saldo a favor del periodo anterior", "signo": "−",
     "caldas": "Sin código (OCC-209 «saldo a favor» existe solo en Autorretención)",
     "estrella": "Sin concepto: lo absorbe el ajuste de cierre", "copacabana": "Sin concepto: lo absorbe el ajuste de cierre",
     "propuesta": "R32"},
    {"k": "36", "significado": "Descuento por pronto pago", "signo": "−",
     "caldas": "Sin código", "estrella": "Sin concepto: lo absorbe el ajuste de cierre",
     "copacabana": "Sin concepto: lo absorbe el ajuste de cierre", "propuesta": "R36"},
    {"k": "37", "significado": "Intereses de mora", "signo": "+",
     "caldas": "OCC-23", "estrella": "IntlCOM", "copacabana": "10113", "propuesta": None},
    {"k": "39", "significado": "Pago voluntario", "signo": "+",
     "caldas": "OCC-0048 / 0047 / 046 en proporción al ICA", "estrella": "HDA838 (un solo concepto)",
     "copacabana": "10148 / 10147 / 10149 por tipo", "propuesta": None},
    {"k": "40 − Σ", "significado": "Residuo entre r40 y la suma de conceptos", "signo": "±",
     "caldas": "Solo si es positivo y no lo explica un pendiente: se carga al ICA predominante (regla sin validar, H-C8)",
     "estrella": "Se descuenta o suma al concepto positivo mayor (cuadre artificial)",
     "copacabana": "Se descuenta o suma al concepto positivo mayor (cuadre artificial)", "propuesta": "HC8"},
]


def agrupar(proceso):
    """Inconsistencias actuales agrupadas por causa raíz: [{clave, origen, titulo, radicados,
    valor, propuesta, ejemplos}]. Valor = suma de |diferencia| de los radicados del grupo."""
    from etl.models import EncabezadoCXC
    cat = oc.Catalogo(proceso.municipio)
    grupos = OrderedDict()
    for consec, extra in (EncabezadoCXC.objects.filter(proceso=proceso)
                          .exclude(datos_extra__cuadre__estado=cc.CUADRADO)
                          .values_list("consecutivo_cxc", "datos_extra").iterator()):
        c = (extra or {}).get("cuadre") or {}
        for x in oc.diagnosticar(extra, cat):
            p = sc.propuesta_para(x)
            if p:
                clave, titulo = p["id"], p["titulo"]
            elif x.get("clave"):
                clave, titulo = x["clave"], oc.CLAVES.get(x["clave"], x["causa"][:110])
            else:
                clave, titulo = x["origen"] + ":" + x["causa"][:40], x["causa"].split(":")[0][:110]
            g = grupos.setdefault(clave, {"clave": clave, "origen": x["origen_txt"], "titulo": titulo,
                                          "confianza_txt": sc.CONFIANZA.get((p or {}).get("confianza"), ""),
                                          "radicados": set(), "valor": 0.0, "propuesta": p, "accion": x["accion"]})
            if consec not in g["radicados"]:
                g["radicados"].add(consec)
                g["valor"] += abs(float(c.get("diferencia") or 0))
    out = sorted(grupos.values(), key=lambda g: -len(g["radicados"]))
    for g in out:
        g["n"] = len(g["radicados"])
        g["ejemplos"] = sorted(g["radicados"], key=lambda v: int(v) if v.isdigit() else 0)[:8]
    return out


def comparacion_ciiu(proceso):
    """Una fila por CIIU pendiente de Caldas, con su clasificación en los cinco municipios."""
    from etl.models import EncabezadoCXC
    from muni.models import CIIUMunicipio
    pend = OrderedDict()
    for consec, extra in (EncabezadoCXC.objects.filter(proceso=proceso, datos_extra__cuadre__estado=cc.PEND_HOMOLOGACION)
                          .values_list("consecutivo_cxc", "datos_extra").iterator()):
        for p in (extra.get("cuadre") or {}).get("ciiu_pendientes") or []:
            d = pend.setdefault(p["codigo"], {"codigo": p["codigo"], "radicados": set(), "valor": 0.0, "desc": "",
                                              "tarifas_declaradas": set()})
            d["radicados"].add(consec)
            d["valor"] += float(p["valor"])
            for a in extra.get("actividades") or []:
                if a.get("codigo") == p["codigo"]:
                    if a.get("fuente") and "-" in a["fuente"]:
                        d["desc"] = d["desc"] or a["fuente"].split("-", 1)[1].strip()
                    if a.get("tarifa") is not None:
                        d["tarifas_declaradas"].add(a["tarifa"])
    filas = []
    for cod, d in pend.items():
        por_m = {}
        for m, _ in MUNICIPIOS:
            x = CIIUMunicipio.objects.filter(municipio__codigo=m, codigo=cod).values_list("tipo", "tarifa").first()
            hay = CIIUMunicipio.objects.filter(municipio__codigo=m).exists()
            por_m[m] = (f"{x[0] or 'sin tipo'}" + (f" · {x[1]:g} ‰" if x[1] is not None else "")) if x else (
                "No está" if hay else "Sin codificación cargada")
        similares = list(CIIUMunicipio.objects.filter(municipio=proceso.municipio, codigo__startswith=cod[:3])
                         .exclude(codigo=cod).values_list("codigo", "tipo", "tarifa"))
        p = sc.POR_ID.get(f"CIIU-{cod}") or {}
        tipo_sug = next(iter((p.get("sim") or {}).get("ciiu", {}).values()), "")
        filas.append({
            "codigo": cod, "descripcion": d["desc"], "radicados": len(d["radicados"]), "valor": d["valor"],
            "tarifas_declaradas": ", ".join(f"{t:g} ‰" for t in sorted(d["tarifas_declaradas"])) or "—",
            "municipios": por_m,
            "similares_caldas": ", ".join(f"{c} {t or ''} {ta:g} ‰" if ta is not None else f"{c} {t or ''}"
                                          for c, t, ta in similares) or "—",
            "propuesta": tipo_sug or "Sin propuesta",
            "concepto": OCC_POR_TIPO.get(tipo_sug, "—"),
            "confianza": sc.CONFIANZA.get(p.get("confianza"), "Sin equivalencia"),
            "evidencia": " ".join(p.get("evidencia") or []), "validaciones": " ".join(p.get("validaciones") or []),
        })
    return filas


def catalogos_identicos():
    """Hallazgo: ¿la codificación de Caldas es copia de la de otro municipio?"""
    from muni.models import CIIUMunicipio
    base = set(CIIUMunicipio.objects.filter(municipio__codigo="CALDAS").values_list("codigo", "tipo", "tarifa"))
    out = []
    for m, nombre in MUNICIPIOS[1:]:
        otro = set(CIIUMunicipio.objects.filter(municipio__codigo=m).values_list("codigo", "tipo", "tarifa"))
        if base and otro:
            out.append({"municipio": nombre, "iguales": len(base & otro), "caldas": len(base), "otro": len(otro)})
    return out


def excel(proceso, sim):
    """Reporte consolidado de soluciones (10 hojas)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    AZUL, AZUL2 = "0B43F7", "1B3A6B"
    head = (Font(name="Calibri", size=10, bold=True, color="FFFFFF"), PatternFill("solid", fgColor=AZUL))
    moneda = '"$" #,##0;[Red]-"$" #,##0'

    def hoja(wb, titulo, cab, filas, anchos, monedas=(), envolver=()):
        ws = wb.create_sheet(titulo)
        ws.append(cab)
        for i in range(1, len(cab) + 1):
            ws.cell(1, i).font, ws.cell(1, i).fill = head
            ws.cell(1, i).alignment = Alignment(wrap_text=True, vertical="center")
        for f in filas:
            ws.append(f)
        for i, w in enumerate(anchos, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for col in monedas:
            for c in ws[col][1:]:
                c.number_format = moneda
        for col in envolver:
            for c in ws[col][1:]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
        return ws

    grupos = agrupar(proceso)
    ciiu = comparacion_ciiu(proceso)
    props = [x for x in (sim or {}).get("propuestas", [])]
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen ejecutivo"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "GOBS · Cuadra ICA"
    ws["A1"].font = Font(size=10, bold=True, color=AZUL)
    ws["A2"] = "Homologación comparativa y soluciones · Caldas Declare y Pague"
    ws["A2"].font = Font(size=15, bold=True, color=AZUL2)
    ws["A3"] = ("Propuestas, no reglas confirmadas. Ninguna se aplica sin aprobación funcional de Caldas. "
                "Las simulaciones usan el procesador real en memoria y códigos SIM-* que no existen en SAIMYR.")
    ws["A3"].alignment = Alignment(wrap_text=True)
    ws.merge_cells("A3:D3")
    ws.row_dimensions[3].height = 32
    r = 5
    resumen = cc.resumen(proceso)
    for k, v in [("Radicados del proceso", sum(resumen.values())),
                 ("Cuadrados", resumen.get(cc.CUADRADO, 0)),
                 ("No cuadrados", sum(v for k, v in resumen.items() if k not in (cc.CUADRADO, cc.SIN_EVALUAR))),
                 ("Grupos de causa raíz", len(grupos)),
                 ("Simulación sobre la carga", f"#{sim['fuente'].pk} · {sim['radicados']} radicados" if sim and sim.get("fuente") else "No disponible")]:
        ws.cell(r, 1, k).font = Font(bold=True)
        ws.cell(r, 2, v)
        r += 1
    if sim and sim.get("combinada"):
        cb = sim["combinada"]
        ws.cell(r, 1, "Si se aprueban las candidatas con alta confianza").font = Font(bold=True)
        ws.cell(r, 2, f"{', '.join(cb['propuestas'])}: cuadrados {cb['cuadrados_antes']} → {cb['cuadrados_despues']} "
                      f"de {cb['radicados']}")
        r += 1
    for m in catalogos_identicos():
        if m["iguales"] == m["caldas"] == m["otro"]:
            ws.cell(r, 1, "Hallazgo").font = Font(bold=True, color="9A6400")
            ws.cell(r, 2, f"La codificación CIIU de Caldas es idéntica a la de {m['municipio']} "
                          f"({m['iguales']} códigos, mismo tipo y tarifa). Confirmar que es la de Caldas.")
            r += 1
    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 90

    hoja(wb, "Comparación CIIU",
         ["Código", "Descripción declarada", "Radicados", "Impuesto declarado", "Tarifa declarada",
          *[n for _, n in MUNICIPIOS], "Códigos parecidos en Caldas", "Clasificación propuesta", "Concepto",
          "Confianza", "Evidencia", "Validaciones pendientes"],
         [[f["codigo"], f["descripcion"], f["radicados"], f["valor"], f["tarifas_declaradas"],
           *[f["municipios"][m] for m, _ in MUNICIPIOS], f["similares_caldas"], f["propuesta"], f["concepto"],
           f["confianza"], f["evidencia"], f["validaciones"]] for f in ciiu],
         [8, 40, 10, 16, 12, 16, 16, 16, 16, 20, 30, 16, 11, 22, 70, 55], monedas=("D",), envolver=("B", "O", "P"))

    hoja(wb, "Comparación conceptos SAIMYR",
         ["Renglón", "Significado", "Signo", "Caldas", "La Estrella", "Copacabana", "Envigado / Sabaneta",
          "Propuesta", "Confianza"],
         [[x["k"], x["significado"], x["signo"], x["caldas"], x["estrella"], x["copacabana"],
           "No procesan Declare y Pague", x["propuesta"] or "Ya homologado",
           sc.CONFIANZA.get((sc.POR_ID.get(x["propuesta"]) or {}).get("confianza"), "—") if x["propuesta"] else "—"]
          for x in RENGLONES],
         [9, 40, 7, 40, 40, 44, 22, 12, 24], envolver=("B", "D", "E", "F"))

    hoja(wb, "Reglas equivalentes",
         ["Tema", "Caldas", "La Estrella / Copacabana", "¿Adaptable a Caldas?"],
         [["Reparto por tipo (I/C/S)", "Pago voluntario (39) en proporción al ICA de cada tipo",
           "Retenciones, autorretenciones, anticipo, exoneración y pago voluntario en proporción al ICA",
           "Sí, para los renglones que Caldas homologue por tipo (patrón ya existente en caldas.py)."],
          ["Ajuste de cierre", "Solo diferencias positivas y no explicadas, al ICA predominante (sin validar)",
           "Cualquier diferencia al concepto positivo mayor",
           "No: cuadra matemáticamente pero reclasifica valores (anticipos, saldos a favor, descuentos) como ICA."],
          ["Redondeo a mil", "No", "base.py redondea r40 al millar antes del cierre (Copacabana)",
           "No sin validación: cambia el total declarado."],
          ["Sanciones por tipo", "OCC-04 … OCC-10 según el tipo de sanción", "Un solo concepto de sanción",
           "Caldas ya es más detallado."],
          ["Diferencias negativas", "Se reportan (no se ajustan)", "Se restan del concepto mayor", "Mantener el criterio de Caldas."]],
         [26, 50, 55, 60], envolver=("B", "C", "D"))

    hoja(wb, "Inconsistencias agrupadas",
         ["Causa raíz", "Origen", "Radicados", "Diferencia asociada", "Propuesta", "Confianza", "Acción", "Ejemplos"],
         [[g["titulo"], g["origen"], g["n"], g["valor"], (g["propuesta"] or {}).get("id", "—"),
           sc.CONFIANZA.get((g["propuesta"] or {}).get("confianza"), "—"), g["accion"], ", ".join(g["ejemplos"])]
          for g in grupos],
         [50, 24, 10, 18, 12, 24, 70, 40], monedas=("D",), envolver=("A", "G"))

    hoja(wb, "Soluciones propuestas",
         ["Id", "Propuesta", "Confianza", "Sugerencia", "Evidencia", "Validaciones pendientes", "Riesgos"],
         [[p["id"], p["titulo"], sc.CONFIANZA[p["confianza"]], p["sugerencia"], " ".join(p["evidencia"]),
           " ".join(p["validaciones"]), p["riesgos"]] for p in sc.PROPUESTAS],
         [11, 34, 22, 60, 80, 55, 45], envolver=("D", "E", "F", "G"))

    hoja(wb, "Simulación antes y después",
         ["Propuesta", "Confianza", "Radicados afectados", "Cuadrados antes", "Cuadrados después", "Siguen pendientes",
          "Diferencia antes", "Diferencia después", "Diferencia resuelta"],
         [[x["p"]["titulo"], sc.CONFIANZA[x["p"]["confianza"]],
           *((x["r"]["afectados"], x["r"]["cuadrados_antes"], x["r"]["cuadrados_despues"], x["r"]["siguen_pendientes"],
              x["r"]["dif_antes"], x["r"]["dif_despues"], x["r"]["valor_resuelto"]) if x["r"] else ("No simulable",) + ("",) * 6)]
          for x in props],
         [40, 24, 12, 12, 12, 12, 18, 18, 18], monedas=("G", "H", "I"))

    resueltos, pendientes = [], []
    for x in props:
        for f in (x["r"] or {}).get("filas", []):
            fila = [f["radicado"], x["p"]["id"], cc.ESTADOS.get(f["estado_antes"], f["estado_antes"]),
                    cc.ESTADOS.get(f["estado_despues"], f["estado_despues"]), f["dif_antes"], f["dif_despues"],
                    ", ".join(f"{k} {v:,.0f}".replace(",", ".") for k, v in f["cambios"].items())]
            (resueltos if f["estado_despues"] == cc.CUADRADO else pendientes).append(
                fila if f["estado_despues"] == cc.CUADRADO else fila + [" | ".join(f["motivos_despues"])[:500]])
    hoja(wb, "Radicados que se resolverían",
         ["Radicado", "Propuesta", "Estado actual", "Estado simulado", "Diferencia actual", "Diferencia simulada",
          "Conceptos simulados (código: valor)"], resueltos, [10, 12, 24, 22, 16, 16, 60], monedas=("E", "F"))
    hoja(wb, "Radicados pendientes",
         ["Radicado", "Propuesta", "Estado actual", "Estado simulado", "Diferencia actual", "Diferencia simulada",
          "Conceptos simulados", "Lo que sigue pendiente"], pendientes, [10, 12, 24, 22, 16, 16, 40, 80],
         monedas=("E", "F"), envolver=("H",))

    hoja(wb, "Decisiones para aprobación",
         ["#", "Decisión", "Quién", "Efecto si se aprueba (simulación)"],
         [[1, "Clasificar CIIU 7110 como SERVICIOS en Caldas (o corregir el formulario a 7111/7112)", "Hacienda Caldas",
           _efecto(props, "CIIU-7110")],
          [2, "Crear los códigos SAIMYR de anticipo del año anterior (I/C/S) y su reparto por tipo", "Caldas / SAIMYR",
           _efecto(props, "R29")],
          [3, "Definir códigos para r22, r26, r30, r32 y r36", "Caldas / SAIMYR", "Ver hoja Simulación"],
          [4, "Confirmar si 0002 / 0001 / 0003 son registros de prueba o códigos propios", "Caldas / GOBS",
           _efecto(props, "CIIU-0002")],
          [5, "Regla para r38 que no cumple 35 − 36 + 37 (hoy se carga al ICA)", "Usuario / Caldas",
           "Requiere consultar GOBS antes de decidir"],
          [6, "Confirmar que la codificación CIIU cargada es la de Caldas (idéntica a La Estrella)", "Hacienda Caldas", "—"]],
         [5, 80, 22, 60], envolver=("B", "D"))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _efecto(props, pid):
    x = next((x for x in props if x["p"]["id"] == pid), None)
    if not x or not x["r"]:
        return "—"
    r = x["r"]
    return (f"{r['cuadrados_despues']} de {r['afectados']} radicados quedarían cuadrados; diferencia resuelta "
            f"$ {r['valor_resuelto']:,.0f}".replace(",", "."))
