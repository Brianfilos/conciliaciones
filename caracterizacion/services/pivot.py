"""
Tablas dinámicas NATIVAS de Excel en un .xlsx generado con openpyxl.

openpyxl conserva tablas dinámicas existentes pero no las crea, y XlsxWriter tampoco las crea.
Aquí se agregan las partes OOXML mínimas (ECMA-376, SpreadsheetML):
  xl/pivotCache/pivotCacheDefinitionN.xml   (origen: una tabla estructurada del libro, sin registros)
  xl/pivotTables/pivotTableN.xml            (filas, columnas, filtros, valores)
más sus relaciones, los tipos de contenido y <pivotCaches> en workbook.xml.

La caché se marca refreshOnLoad="1" y saveData="0": Excel reconstruye la tabla dinámica con los
datos de la tabla estructurada al abrir el archivo. No hay macros ni enlaces externos, y el servidor
no necesita Excel. El funcionario puede cambiar filas, columnas, filtros y campos, y «Actualizar».

Solo escribe texto XML escapado (xml.sax.saxutils); los nombres de campo vienen del código.
"""
import io
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
REL_CACHE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/pivotCacheDefinition"
REL_TABLE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/pivotTable"
CT_CACHE = "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheDefinition+xml"
CT_TABLE = "application/vnd.openxmlformats-officedocument.spreadsheetml.pivotTable+xml"


@dataclass
class TablaDinamica:
    nombre: str                 # nombre de la tabla dinámica
    hoja_destino: str           # hoja donde se dibuja
    tabla_origen: str           # nombre de la tabla estructurada (ListObject) con los datos
    hoja_origen: str
    rango_origen: str           # "A1:H120" (incluye encabezado)
    campos: list                # encabezados de la tabla origen, en orden
    filas: list = field(default_factory=list)
    columnas: list = field(default_factory=list)
    filtros: list = field(default_factory=list)
    # [(campo, nombre visible, "count"|"sum", mostrar_como|None)]  mostrar_como: "percentOfTotal"
    valores: list = field(default_factory=list)


def _cache_xml(t):
    campos = "".join(
        f'<cacheField name={quoteattr(c)} numFmtId="0"><sharedItems containsBlank="1" count="1"><m/></sharedItems>'
        f"</cacheField>" for c in t.campos)
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<pivotCacheDefinition xmlns="{NS_MAIN}" xmlns:r="{NS_R}" saveData="0" refreshOnLoad="1" '
            f'createdVersion="6" refreshedVersion="6" minRefreshableVersion="3" recordCount="0">'
            f'<cacheSource type="worksheet"><worksheetSource ref={quoteattr(t.rango_origen)} '
            f'sheet={quoteattr(t.hoja_origen)}/></cacheSource>'
            f'<cacheFields count="{len(t.campos)}">{campos}</cacheFields></pivotCacheDefinition>')


def _tabla_xml(t, cache_id):
    idx = {c: i for i, c in enumerate(t.campos)}
    for c in t.filas + t.columnas + t.filtros + [v[0] for v in t.valores]:
        if c not in idx:
            raise ValueError(f"Campo inexistente en la tabla dinámica {t.nombre}: {c}")
    datos = {idx[v[0]] for v in t.valores}
    pf = []
    for i, c in enumerate(t.campos):
        attrs = ' showAll="0"'
        eje = ("axisRow" if c in t.filas else "axisCol" if c in t.columnas else "axisPage" if c in t.filtros else None)
        if i in datos:
            attrs = ' dataField="1"' + attrs
        if eje:
            pf.append(f'<pivotField axis="{eje}"{attrs}><items count="2"><item x="0"/><item t="default"/></items>'
                      f"</pivotField>")
        else:
            pf.append(f"<pivotField{attrs}/>")
    filas = "".join(f'<field x="{idx[c]}"/>' for c in t.filas)
    cols = [f'<field x="{idx[c]}"/>' for c in t.columnas]
    if len(t.valores) > 1:
        cols.append('<field x="-2"/>')
    pag = "".join(f'<pageField fld="{idx[c]}" hier="-1"/>' for c in t.filtros)
    dfs = []
    for campo, nombre, func, mostrar in t.valores:
        extra = f' showDataAs="{mostrar}" numFmtId="10"' if mostrar else ""
        dfs.append(f'<dataField name={quoteattr(nombre)} fld="{idx[campo]}" subtotal="{func}"{extra} '
                   f'baseField="0" baseItem="0"/>')
    fila_inicio = 3 + len(t.filtros) if t.filtros else 3
    xml = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n',
           f'<pivotTableDefinition xmlns="{NS_MAIN}" name={quoteattr(t.nombre)} cacheId="{cache_id}" '
           f'applyNumberFormats="0" applyBorderFormats="0" applyFontFormats="0" applyPatternFormats="0" '
           f'applyAlignmentFormats="0" applyWidthHeightFormats="1" dataCaption="Valores" updatedVersion="6" '
           f'minRefreshableVersion="3" useAutoFormatting="1" itemPrintTitles="1" createdVersion="6" indent="0" '
           f'outline="1" outlineData="1" multipleFieldFilters="0">',
           f'<location ref="A{fila_inicio}:B{fila_inicio + 1}" firstHeaderRow="1" firstDataRow="1" firstDataCol="1"'
           + (f' rowPageCount="{len(t.filtros)}" colPageCount="1"' if t.filtros else "") + "/>",
           f'<pivotFields count="{len(t.campos)}">{"".join(pf)}</pivotFields>']
    if t.filas:
        xml.append(f'<rowFields count="{len(t.filas)}">{filas}</rowFields>')
    if cols:
        xml.append(f'<colFields count="{len(cols)}">{"".join(cols)}</colFields>')
    if t.filtros:
        xml.append(f'<pageFields count="{len(t.filtros)}">{pag}</pageFields>')
    xml.append(f'<dataFields count="{len(dfs)}">{"".join(dfs)}</dataFields>')
    xml.append('<pivotTableStyleInfo name="PivotStyleMedium2" showRowHeaders="1" showColHeaders="1" '
               'showRowStripes="0" showColStripes="0" showLastColumn="1"/></pivotTableDefinition>')
    return "".join(xml)


def _rels(relaciones):
    cuerpo = "".join(f'<Relationship Id="{i}" Type="{t}" Target={quoteattr(d)}/>' for i, t, d in relaciones)
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="{NS_PKG}">{cuerpo}</Relationships>')


def _agregar_rel(xml_rels, rid, tipo, destino):
    nueva = f'<Relationship Id="{rid}" Type="{tipo}" Target={quoteattr(destino)}/>'
    return xml_rels.replace("</Relationships>", nueva + "</Relationships>")


def _rid_libre(xml_rels, base):
    usados = set(re.findall(r'Id="([^"]+)"', xml_rels))
    n = 1
    while f"{base}{n}" in usados:
        n += 1
    return f"{base}{n}"


def agregar(contenido_xlsx: bytes, tablas: list) -> bytes:
    """Devuelve el .xlsx con las tablas dinámicas agregadas."""
    if not tablas:
        return contenido_xlsx
    zin = zipfile.ZipFile(io.BytesIO(contenido_xlsx))
    partes = {n: zin.read(n) for n in zin.namelist()}
    wb = partes["xl/workbook.xml"].decode("utf-8")
    wb_rels = partes["xl/_rels/workbook.xml.rels"].decode("utf-8")
    ct = partes["[Content_Types].xml"].decode("utf-8")

    # hoja -> archivo
    rid_por_hoja = dict(re.findall(r'<sheet[^>]*?name="([^"]+)"[^>]*?r:id="([^"]+)"', wb))
    if not rid_por_hoja:
        rid_por_hoja = {escape_inv(n): r for r, n in re.findall(r'<sheet[^>]*?r:id="([^"]+)"[^>]*?name="([^"]+)"', wb)}
    rid_por_hoja = {escape_inv(k): v for k, v in rid_por_hoja.items()}
    destino_por_rid = dict(re.findall(r'<Relationship[^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', wb_rels))
    destino_por_rid.update({k: v for v, k in re.findall(r'<Relationship[^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', wb_rels)})

    caches = []
    for n, t in enumerate(tablas, start=1):
        cache_id = 100 + n
        cache_path = f"xl/pivotCache/pivotCacheDefinition{n}.xml"
        tabla_path = f"xl/pivotTables/pivotTable{n}.xml"
        partes[cache_path] = _cache_xml(t).encode("utf-8")
        partes[tabla_path] = _tabla_xml(t, cache_id).encode("utf-8")
        partes[f"xl/pivotTables/_rels/pivotTable{n}.xml.rels"] = _rels(
            [("rId1", REL_CACHE, f"../pivotCache/pivotCacheDefinition{n}.xml")]).encode("utf-8")
        rid = _rid_libre(wb_rels, "rIdPC")
        wb_rels = _agregar_rel(wb_rels, rid, REL_CACHE, f"pivotCache/pivotCacheDefinition{n}.xml")
        caches.append(f'<pivotCache cacheId="{cache_id}" r:id="{rid}"/>')
        ct = ct.replace("</Types>", f'<Override PartName="/{cache_path}" ContentType="{CT_CACHE}"/>'
                                    f'<Override PartName="/{tabla_path}" ContentType="{CT_TABLE}"/></Types>')
        # relación hoja -> tabla dinámica
        destino = destino_por_rid[rid_por_hoja[t.hoja_destino]].lstrip("/")
        hoja_path = destino if destino.startswith("xl/") else posixpath.normpath(posixpath.join("xl", destino))
        rels_path = posixpath.join(posixpath.dirname(hoja_path), "_rels", posixpath.basename(hoja_path) + ".rels")
        rels = partes.get(rels_path, _rels([]).encode("utf-8")).decode("utf-8")
        rels = _agregar_rel(rels, _rid_libre(rels, "rIdPT"), REL_TABLE, f"../pivotTables/pivotTable{n}.xml")
        partes[rels_path] = rels.encode("utf-8")

    bloque = f'<pivotCaches>{"".join(caches)}</pivotCaches>'
    # <pivotCaches> va después de <calcPr> y antes de extLst/fileRecoveryPr/webPublishing (CT_Workbook)
    m = re.search(r"<(smartTagPr|smartTagTypes|webPublishing|fileRecoveryPr|webPublishObjects|extLst)\b", wb)
    wb = (wb[:m.start()] + bloque + wb[m.start():]) if m else wb.replace("</workbook>", bloque + "</workbook>")
    if 'xmlns:r=' not in wb.split(">", 2)[1] + wb.split(">", 2)[0]:
        wb = wb.replace("<workbook ", f'<workbook xmlns:r="{NS_R}" ', 1)
    partes["xl/workbook.xml"] = wb.encode("utf-8")
    partes["xl/_rels/workbook.xml.rels"] = wb_rels.encode("utf-8")
    partes["[Content_Types].xml"] = ct.encode("utf-8")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        orden = ["[Content_Types].xml"] + [n for n in partes if n != "[Content_Types].xml"]
        for n in orden:
            z.writestr(n, partes[n])
    return out.getvalue()


def escape_inv(s):
    return s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'")


__all__ = ["TablaDinamica", "agregar", "escape"]
