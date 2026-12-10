"""
Pruebas de la caracterización empresarial. Solo datos SINTÉTICOS (caracterizacion/sintetico.py):
ningún dato real de contribuyentes. No conectan a GOBS.

Cobertura: unidades de análisis y deduplicación, estados, correcciones y años incompletos,
actividad principal/secundaria, CIIU con cero inicial, gastronomía principal/cualquiera, tamaño
(Decreto 957, UVT, sector asimilado, sin información), candidatos y clasificación con aprobación,
filtros, información no disponible ≠ 0, aislamiento municipal (URL, parámetros, POST, caché),
permisos (agregado / detalle / sensibles), Excel (4 modos, tipos, fórmulas, tablas dinámicas,
gráficos, coincidencia con el tablero) y lectura de GOBS solo con SELECT.
"""
import io
import zipfile
from datetime import date
from unittest import mock
from xml.etree import ElementTree as ET

import pandas as pd
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from caracterizacion.models import ClasificacionActividad
from openpyxl import load_workbook

from django.contrib.auth.models import Permission

from accounts import catalogo
from accounts.models import CustomUser, Rol
from auditoria.models import EventoAuditoria
from caracterizacion import ciiu, sintetico
from caracterizacion.models import ClasificacionComercial, CorteCaracterizacion
from caracterizacion.services import construir, corte as corte_srv, excel, motor, pivot
from muni.models import Municipio

FC = sintetico.FECHA_CORTE


def _u(nombre, mun=None, rol="OPERADOR"):
    return CustomUser.objects.create_user(nombre, f"{nombre}@x.invalid", "Clave-Segura-2026", municipio=mun, rol=rol)


class ConstruirTests(TestCase):
    """Funciones puras: sin base de datos de GOBS."""

    @classmethod
    def setUpTestData(cls):
        regs, cls.acts, cls.cal = construir.construir(sintetico.datos("Municipio Demo"), "Municipio Demo", FC)
        cls.r = {x["id_registro"]: x for x in regs}

    def test_documento_normalizado_sin_dv_y_puntos(self):
        self.assertEqual(construir.normalizar_documento("800.123.456-1"), "800123456")
        self.assertEqual(construir.normalizar_documento(1234567.0), "1234567")
        self.assertEqual(construir.normalizar_documento("12"), "")
        self.assertEqual(self.r["1"]["documento"], self.r["2"]["documento"])
        self.assertEqual(self.r["13"]["documento"], "10000013")      # tomado de CedulaNIT del productor

    def test_estados_por_ultimo_tramite(self):
        self.assertEqual(self.r["6"]["estado"], "CANCELADO")
        self.assertEqual(self.r["7"]["estado"], "ACTIVO")           # cancelado y luego reinscrito
        self.assertEqual(self.r["8"]["estado"], "ANULADO")
        self.assertEqual(self.r["9"]["estado"], "SIN_ESTADO")
        self.assertIn("RIT", self.r["6"]["estado_evidencia"])

    def test_declarar_no_vuelve_activo(self):
        # El 9 no tiene trámite; aunque declarara, el estado no se inventa
        d = sintetico.datos()
        d["dyp"] = pd.concat([d["dyp"], pd.DataFrame([[9, 109, 1009, "2026-03-01", "2025", 10, 10]],
                                                     columns=d["dyp"].columns)])
        regs, _, _ = construir.construir(d, "Municipio Demo", FC)
        nueve = next(x for x in regs if x["id_registro"] == "9")
        self.assertEqual(nueve["estado"], "SIN_ESTADO")
        self.assertTrue(nueve["declaro_reciente"])

    def test_correccion_y_ano_incompleto(self):
        self.assertEqual(self.r["5"]["ano_ingresos"], 2025)
        self.assertEqual(self.r["5"]["ingresos_totales"], 7_000_000_000)
        self.assertEqual(self.cal["declaraciones_reemplazadas"], 1)
        self.assertEqual(self.cal["declaraciones_ano_incompleto"], 1)

    def test_actividad_principal_y_secundarias(self):
        self.assertEqual(self.r["3"]["ciiu_principal"], "5611")
        self.assertEqual(self.r["3"]["ciiu_origen"], "ICA")
        self.assertEqual({a["ciiu"] for a in self.acts["3"]}, {"5611", "5630", "4711"})
        self.assertEqual(self.r["4"]["ciiu_principal"], "4711")
        self.assertEqual(self.r["7"]["ciiu_origen"], "RIT")

    def test_ciiu_con_cero_inicial(self):
        self.assertEqual(self.r["12"]["ciiu_principal"], "0111")
        self.assertEqual(ciiu.seccion("0111"), "A")
        self.assertEqual(ciiu.sector_decreto("0111"), ("MANUFACTURA", True))
        self.assertEqual(ciiu.separar("4923 -Transporte de carga -HDA674 -servicios"), ("4923", "Transporte de carga"))
        self.assertEqual(ciiu.separar("sin código"), (None, ""))

    def test_sedes_vigentes_y_numero_de_establecimientos_no_creible(self):
        self.assertEqual(self.r["15"]["sedes"], 1)                       # la otra sede se canceló antes del corte
        self.assertIsNone(self.r["9"]["establecimientos_declarados"])    # 55268779: error de digitación
        self.assertFalse(self.r["14"]["notifica_en_municipio"])


class BaseCorte(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ma = Municipio.objects.create(codigo="MUNIA", nombre="Municipio A", tiene_procesos=True)
        cls.mb = Municipio.objects.create(codigo="MUNIB", nombre="Municipio B", tiene_procesos=True)
        cls.ca = corte_srv.crear_desde_datos(cls.ma, sintetico.datos("Municipio A"), fuente="SINTETICO", fecha_corte=FC)
        # Municipio B: solo los registros 1 a 4 (estructura distinta, otros conteos)
        d = sintetico.datos("Municipio B")
        d["est"] = d["est"][d["est"]["Id Establecimiento"] <= 4]
        cls.cb = corte_srv.crear_desde_datos(cls.mb, d, fuente="SINTETICO", fecha_corte=FC)
        cls.sa = _u("superadmin", rol="SUPERADMIN")
        cls.adm_a = _u("adminA", cls.ma, "ADMIN")
        cls.adm_b = _u("adminB", cls.mb, "ADMIN")
        cls.consulta_a = _u("consultaA", cls.ma, "CONSULTA")
        cls.analista_a = _u("analistaA", cls.ma, "ANALITICO")
        cls.auditor_a = _u("auditorA", cls.ma, "AUDITOR")
        cls.adm_a2 = _u("adminA2", cls.ma, "ADMIN")

    def setUp(self):
        cache.clear()


class MotorTests(BaseCorte):
    def k(self, **f):
        return motor.calcular(self.ca, f)["kpi"]

    def test_unidades_distintas_sin_duplicar(self):
        k = self.k()
        self.assertEqual(k["registros"], 15)                    # 16 menos el anulado
        self.assertEqual(k["contribuyentes_registrados"], 14)  # 1 y 2 son el mismo documento
        self.assertEqual(k["contribuyentes_activos"], 12)
        self.assertEqual(k["establecimientos"], 13)
        self.assertEqual(k["establecimientos_activos"], 12)
        self.assertIsNone(k["activos_confirmados"])            # no disponible: no es cero

    def test_gastronomia_principal_y_cualquier_actividad(self):
        # 5611, 5621 y 1081 (panadería: cuenta desde la decisión C3 del 2026-12-10)
        self.assertEqual(self.k()["gastro_establecimientos"], 3)
        self.assertEqual(self.k(alcance="cualquiera")["gastro_establecimientos"], 4)   # + 5613 secundaria
        d = motor.calcular(self.ca, {"alcance": "cualquiera"})["dist"]["gastro"]
        self.assertEqual(sum(x["n"] for x in d), 4)            # sin duplicar el restaurante con 5611+5630

    def test_tamano_decreto_957(self):
        k = self.k()
        self.assertEqual((k["tamano_micro"], k["tamano_pequena"], k["tamano_mediana"], k["tamano_grande"],
                          k["tamano_sin_info"]), (4, 3, 0, 1, 4))
        self.assertEqual(sum(k[f"tamano_{t}"] for t in ("micro", "pequena", "mediana", "grande", "sin_info")),
                         k["contribuyentes_activos"])

    def test_tamano_sin_ingresos_no_es_micro(self):
        filas = motor.filas_filtradas(self.ca, {})
        cero = next(f for f in filas if f["id_registro"] == "11")
        self.assertEqual(cero["tamano"], "SIN_INFO")
        self.assertIn("cero", cero["tamano_motivo"])

    def test_candidatos_y_confirmacion(self):
        k = self.k()
        self.assertEqual(k["comercial_candidatos"], 1)
        self.assertEqual(k["comercial_total"], 0)
        ClasificacionComercial.objects.create(
            municipio=self.ma, documento="800123456", categoria="CADENA", estado="CONFIRMADA", motivo="m",
            evidencia="e", fuente="f", solicitado_por=self.adm_a, decidido_por=self.sa)
        k = self.k()
        self.assertEqual(k["comercial_cadena"], 1)
        self.assertEqual(k["comercial_total"], 1)
        com = {x["clave"]: x for x in motor.calcular(self.ca, {})["dist"]["comercial"]}
        self.assertEqual(com["CADENA"]["confirmados_establecimientos"], 2)
        self.assertEqual(com["CADENA"]["candidatos_empresas"], 0)
        self.assertEqual(com["GRAN_SUPERFICIE"]["candidatos_empresas"], 1)

    def test_filtros_y_porcentajes(self):
        d = motor.calcular(self.ca, {"estado": "ACTIVO"})
        act = d["dist"]["actividad_completa"]
        self.assertEqual(sum(x["n"] for x in act), d["kpi"]["establecimientos_activos"])
        self.assertAlmostEqual(sum(x["pct"] for x in act), 100, delta=0.6)
        self.assertEqual(motor.calcular(self.ca, {"ciiu": "5613", "alcance": "cualquiera"})["kpi"]["registros"], 1)
        self.assertEqual(motor.calcular(self.ca, {"ciiu": "5613"})["kpi"]["registros"], 0)
        c = motor.calcular(self.ca, {}, "contribuyentes")["dist"]["actividad_completa"]
        self.assertEqual(next(x["n"] for x in c if x["clave"] == "4711"), 2)

    def test_no_disponible_cuando_la_fuente_no_trae_la_variable(self):
        d = sintetico.datos("Municipio A")
        d["dyp"], d["act"], d["rit"] = pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
        c = corte_srv.crear_desde_datos(self.ma, d, fuente="SINTETICO", fecha_corte=FC)
        k = motor.calcular(c, {})["kpi"]
        self.assertIsNone(k["tamano_micro"])
        self.assertIsNone(k["gastro_establecimientos"])
        self.assertIsNone(k["registros_activos"])
        self.assertEqual(k["registros"], 16)

    def test_fecha_de_datos_sin_zona_horaria(self):
        from datetime import datetime
        c = corte_srv.crear_desde_datos(self.ma, sintetico.datos("Municipio A"), fuente="SINTETICO", fecha_corte=FC,
                                        datos_al=datetime(2026, 12, 9, 5, 0))
        self.assertFalse(c.datos_al.tzinfo is None)
        excel.generar(c, {}, "establecimientos", ["resumen"], "valores")   # no falla con localtime()

    def test_version_de_reglas_y_trazabilidad(self):
        self.assertTrue(self.ca.version_reglas.startswith("car-1.0+"))
        self.assertIn("calidad", self.ca.resumen)


class AislamientoTests(BaseCorte):
    def test_parametro_municipio_ajeno_se_ignora(self):
        self.client.force_login(self.adm_a)
        r = self.client.get(reverse("caracterizacion_datos"), {"municipio": "MUNIB"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["corte"]["id"], self.ca.id)
        r = self.client.get(reverse("caracterizacion_detalle"), {"municipio": "MUNIB", "q": "Comercial"})
        self.assertEqual(r.json()["total"], 2)    # los dos de A, nunca los de B

    def test_post_de_exportacion_con_municipio_ajeno(self):
        self.client.force_login(self.adm_a)
        r = self.client.post(reverse("caracterizacion_exportar") + "?municipio=MUNIB",
                             {"modo": "valores", "hojas": ["resumen"]})
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.content))["01_Resumen"]
        self.assertIn("Municipio A", [c.value for c in ws["B"]])

    def test_decidir_clasificacion_de_otro_municipio_404(self):
        c = ClasificacionComercial.objects.create(municipio=self.mb, documento="800123456", categoria="CADENA",
                                                  motivo="m", evidencia="e", fuente="f", solicitado_por=self.adm_b)
        self.client.force_login(self.sa)
        self.client.force_login(self.adm_a)
        r = self.client.post(reverse("caracterizacion_clasificacion_decidir", args=[c.pk]),
                             {"decision": "CONFIRMADA", "observacion": "x"})
        self.assertIn(r.status_code, (403, 404))
        c.refresh_from_db()
        self.assertEqual(c.estado, "SUGERIDA")

    def test_cache_no_se_comparte_entre_municipios(self):
        a = motor.calcular(self.ca, {})["kpi"]["registros"]
        b = motor.calcular(self.cb, {})["kpi"]["registros"]
        self.assertNotEqual(a, b)
        self.assertEqual(b, 4)

    def test_superadmin_elige_municipio(self):
        self.client.force_login(self.sa)
        r = self.client.get(reverse("caracterizacion_datos"), {"municipio": "MUNIB"})
        self.assertEqual(r.json()["corte"]["id"], self.cb.id)


class PermisosTests(BaseCorte):
    def test_matriz_autorizada(self):
        esperado = {
            "ADMIN": {"consultar", "detalle", "exportar", "exportar_detalle", "crear", "ejecutar", "aprobar"},
            "OPERADOR": {"consultar", "detalle", "exportar", "exportar_detalle", "crear"},
            "ANALITICO": {"consultar", "detalle", "exportar", "exportar_detalle", "crear"},
            "AUDITOR": {"consultar", "detalle", "exportar"},
            "CONSULTA": {"consultar"},
        }
        for codigo, acciones in esperado.items():
            grupo = Rol.objects.get(codigo=codigo).grupo
            reales = {p.split("__")[1] for p in grupo.permissions.filter(codename__startswith="caracterizacion__")
                      .values_list("codename", flat=True)}
            self.assertEqual(reales, acciones, codigo)
        # «sensibles» solo en el Superadministrador
        con_sensibles = Permission.objects.get(codename="caracterizacion__sensibles").group_set.all()
        self.assertEqual([g.rol_cuadra.codigo for g in con_sensibles], ["SUPERADMIN"])

    def test_superadmin_que_propone_tampoco_aprueba(self):
        c = ClasificacionComercial.objects.create(municipio=self.ma, documento="800123456", categoria="CADENA",
                                                  motivo="m", evidencia="e", fuente="f", solicitado_por=self.sa)
        self.client.force_login(self.sa)
        self.client.post(reverse("caracterizacion_clasificacion_decidir", args=[c.pk]) + "?municipio=MUNIA",
                         {"decision": "CONFIRMADA", "observacion": "ok"})
        c.refresh_from_db()
        self.assertEqual(c.estado, "SUGERIDA")

    def test_consulta_solo_agregados(self):
        self.client.force_login(self.consulta_a)
        self.assertEqual(self.client.get(reverse("caracterizacion")).status_code, 200)
        self.assertEqual(self.client.get(reverse("caracterizacion_detalle")).status_code, 403)
        self.assertEqual(self.client.get(reverse("caracterizacion_exportar")).status_code, 403)
        self.assertEqual(self.client.get(reverse("caracterizacion_clasificaciones")).status_code, 403)
        # la búsqueda por texto no filtra para quien no ve detalle (no revela si un NIT existe)
        r = self.client.get(reverse("caracterizacion_datos"), {"q": "900000003"})
        self.assertEqual(r.json()["kpi"]["registros"], 15)
        self.assertTrue(EventoAuditoria.objects.filter(resultado="DENEGADO").exists())

    def test_admin_ve_detalle_enmascarado(self):
        self.client.force_login(self.adm_a)
        d = self.client.get(reverse("caracterizacion_detalle"), {"q": "Sabores"}).json()
        self.assertEqual(d["filas"][0]["documento"], "***0003")
        self.assertIsNone(d["filas"][0]["ingresos_totales"])
        self.assertNotIn("ingresos_totales", [c for c, _ in d["columnas"]])

    def test_superadmin_ve_sensibles(self):
        self.client.force_login(self.sa)
        d = self.client.get(reverse("caracterizacion_detalle"), {"q": "Sabores"}).json()
        self.assertEqual(d["filas"][0]["documento"], "900000003")
        self.assertEqual(d["filas"][0]["ingresos_totales"], 900_000_000)

    def test_auditor_exporta_solo_consolidado(self):
        self.client.force_login(self.auditor_a)
        r = self.client.post(reverse("caracterizacion_exportar"), {"modo": "valores", "hojas": ["resumen", "detalle"]})
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.content))
        self.assertNotIn("02_Base_Detallada", wb.sheetnames)
        ev = EventoAuditoria.objects.filter(modulo="caracterizacion", accion="exportar").order_by("-id")
        self.assertTrue(ev.filter(resultado="DENEGADO").exists())
        self.assertTrue(ev.exclude(resultado="DENEGADO").exists())

    def test_actualizar_requiere_permiso(self):
        self.client.force_login(self.consulta_a)
        self.assertEqual(self.client.post(reverse("caracterizacion_actualizar")).status_code, 403)

    def test_proponer_y_aprobar_clasificacion(self):
        self.client.force_login(self.adm_a)
        r = self.client.post(reverse("caracterizacion_clasificaciones"),
                             {"documento": "800.123.456", "categoria": "GRAN_SUPERFICIE", "motivo": "m",
                              "evidencia": "visita", "fuente": "acta"})
        self.assertEqual(r.status_code, 302)
        c = ClasificacionComercial.objects.get(municipio=self.ma)
        self.assertEqual((c.documento, c.estado), ("800123456", "SUGERIDA"))
        # quien propone no aprueba (sin excepciones)
        self.client.post(reverse("caracterizacion_clasificacion_decidir", args=[c.pk]),
                         {"decision": "CONFIRMADA", "observacion": "ok"})
        c.refresh_from_db()
        self.assertEqual(c.estado, "SUGERIDA")
        # el operador / analista no tiene «aprobar»
        self.client.force_login(self.analista_a)
        r = self.client.post(reverse("caracterizacion_clasificacion_decidir", args=[c.pk]),
                             {"decision": "CONFIRMADA", "observacion": "ok"})
        self.assertEqual(r.status_code, 403)
        # otro administrador autorizado del municipio sí
        self.client.force_login(self.adm_a2)
        self.client.post(reverse("caracterizacion_clasificacion_decidir", args=[c.pk]),
                         {"decision": "CONFIRMADA", "observacion": "ok"})
        c.refresh_from_db()
        self.assertEqual(c.estado, "CONFIRMADA")
        cache.clear()
        self.assertEqual(motor.calcular(self.ca, {})["kpi"]["comercial_gran_superficie"], 1)

    def test_proponer_documento_inexistente(self):
        self.client.force_login(self.adm_a)
        self.client.post(reverse("caracterizacion_clasificaciones"),
                         {"documento": "123456789", "categoria": "CADENA", "motivo": "m", "evidencia": "e", "fuente": "f"})
        self.assertFalse(ClasificacionComercial.objects.exists())

    def test_pantallas_responden(self):
        self.client.force_login(self.adm_a)
        for n in ("caracterizacion", "caracterizacion_metodologia", "caracterizacion_exportar",
                  "caracterizacion_clasificaciones"):
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)


class ExcelTests(BaseCorte):
    def generar(self, modo, hojas=None, **kw):
        hojas = hojas or [h for h, _ in excel.HOJAS]
        contenido, n, generadas = excel.generar(self.ca, {}, "establecimientos", hojas, modo, con_detalle=True, **kw)
        return contenido, generadas

    def test_cuatro_modos(self):
        for modo in excel.MODOS:
            contenido, generadas = self.generar(modo)
            z = zipfile.ZipFile(io.BytesIO(contenido))
            nombres = z.namelist()
            self.assertFalse(any("vbaProject" in n for n in nombres), modo)
            self.assertFalse(any("externalLink" in n for n in nombres), modo)
            con_pivot = any(n.startswith("xl/pivotTables/") for n in nombres)
            con_chart = any(n.startswith("xl/charts/") for n in nombres)
            self.assertEqual(con_pivot, modo in ("dinamicas", "completo"), modo)
            self.assertEqual(con_chart, modo in ("graficos", "completo"), modo)
            for n in nombres:
                if n.endswith(".xml") or n.endswith(".rels"):
                    ET.fromstring(z.read(n))       # XML bien formado
            load_workbook(io.BytesIO(contenido))   # openpyxl lo abre (no basta para Excel: ver GUIA_EXPORTACIONES_EXCEL)

    def test_tipos_identificadores_fechas_y_formulas(self):
        contenido, _ = self.generar("valores", sensibles=True)
        ws = load_workbook(io.BytesIO(contenido))["02_Base_Detallada"]
        enc = [c.value for c in ws[1]]
        fila = {enc[i]: c for i, c in enumerate(next(r for r in ws.iter_rows(min_row=2) if r[11].value == "0111"))}
        self.assertEqual(fila["CIIU principal"].value, "0111")
        self.assertIsInstance(fila["Ingresos totales (renglón 8)"].value, (int, float))
        self.assertEqual(ws.freeze_panes, "C2")
        self.assertIn("BaseDetallada", ws.tables)
        fechas = [r[9].value for r in ws.iter_rows(min_row=2) if r[9].value]
        self.assertTrue(all(hasattr(f, "year") for f in fechas))
        nombres = [r[2].value for r in ws.iter_rows(min_row=2)]
        peligroso = next(n for n in nombres if "HYPERLINK" in n)
        self.assertTrue(peligroso.startswith("'="))
        self.assertFalse(any(isinstance(c.value, str) and c.data_type == "f" for r in ws.iter_rows() for c in r))

    def test_documento_enmascarado_sin_permiso_sensible(self):
        contenido, _ = self.generar("valores", sensibles=False)
        ws = load_workbook(io.BytesIO(contenido))["02_Base_Detallada"]
        enc = [c.value for c in ws[1]]
        self.assertNotIn("Ingresos totales (renglón 8)", enc)
        docs = [r[enc.index("Documento")].value for r in ws.iter_rows(min_row=2)]
        self.assertTrue(all(d.startswith("***") for d in docs))

    def test_excel_coincide_con_tablero(self):
        contenido, _ = self.generar("valores")
        wb = load_workbook(io.BytesIO(contenido))
        d = motor.calcular(self.ca, {})
        ws = wb["03_Actividad_CIIU"]
        filas = {r[0].value: r[3].value for r in ws.iter_rows(min_row=5) if r[3].value is not None and r[0].value}
        for x in d["dist"]["actividad_completa"]:
            if x["clave"] not in ("SIN", "_OTRAS"):
                self.assertEqual(filas[x["clave"]], x["n"])
        res = {r[0].value: r[1].value for r in wb["01_Resumen"].iter_rows() if r[0].value}
        self.assertEqual(res["Establecimientos activos (estimado)"], d["kpi"]["establecimientos_activos"])
        self.assertEqual(res["Activos confirmados"], "Información no disponible")

    def test_tablas_dinamicas_bases_deduplicadas(self):
        contenido, generadas = self.generar("dinamicas")
        wb = load_workbook(io.BytesIO(contenido))
        for h in ("07a_TD_Actividad", "07b_TD_Gastronomia", "07c_TD_Comercial", "07d_TD_Tamano",
                  "BD_Unidades", "BD_Contribuyentes"):
            self.assertIn(h, generadas)
        k = motor.calcular(self.ca, {})["kpi"]
        self.assertEqual(wb["BD_Unidades"].max_row - 1, k["establecimientos"])
        self.assertEqual(wb["BD_Contribuyentes"].max_row - 1, k["contribuyentes_activos"])
        z = zipfile.ZipFile(io.BytesIO(contenido))
        wbxml = z.read("xl/workbook.xml").decode()
        self.assertIn("<pivotCaches>", wbxml)
        self.assertLess(wbxml.index("</sheets>"), wbxml.index("<pivotCaches>"))
        ct = z.read("[Content_Types].xml").decode()
        self.assertIn("pivotTable+xml", ct)
        cache_xml = z.read("xl/pivotCache/pivotCacheDefinition1.xml").decode()
        self.assertIn('refreshOnLoad="1"', cache_xml)

    def test_base_comercial_cuadra_con_tablero(self):
        # Solo uno de los dos establecimientos del documento sería candidato si se mirara una sola fila
        contenido, _ = self.generar("dinamicas")
        ws = load_workbook(io.BytesIO(contenido))["BD_Comercial"]
        por_cat = {}
        for r in ws.iter_rows(min_row=2, values_only=True):
            if r[2] == "Candidata (sugerida por el sistema)":
                por_cat[r[1]] = por_cat.get(r[1], 0) + 1
        for x in motor.calcular(self.ca, {})["dist"]["comercial"]:
            self.assertEqual(por_cat.get(x["etiqueta"], 0), x["candidatos_empresas"], x["etiqueta"])

    def test_hojas_vacias_no_se_generan(self):
        contenido, n, generadas = excel.generar(self.ca, {"ciiu": "9602"}, "establecimientos",
                                                ["resumen", "gastronomia", "tamano"], "valores")
        self.assertNotIn("04_Gastronomia", generadas)

    def test_neutralizar_formulas(self):
        self.assertEqual(excel.seguro("=1+1"), "'=1+1")
        self.assertEqual(excel.seguro("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(excel.seguro(-5), -5)
        self.assertEqual(excel.seguro("Normal"), "Normal")

    def test_pivot_rechaza_campo_inexistente(self):
        t = pivot.TablaDinamica("x", "h", "t", "h", "A1:B2", ["a", "b"], filas=["z"], valores=[("a", "n", "count", None)])
        with self.assertRaises(ValueError):
            pivot._tabla_xml(t, 1)


class ExtraccionSoloLecturaTests(TestCase):
    def test_solo_select_y_parametros(self):
        from caracterizacion.services import extraccion
        consultas = []

        class Cur:
            description = []

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, q, params=None):
                consultas.append(q if isinstance(q, str) else repr(q))
                self._uno = "information_schema" in consultas[-1]

            def fetchall(self):
                return [("Id Establecimiento",)] if self._uno else []

        class Conn:
            def cursor(self):
                return Cur()

            def close(self):
                pass

        with mock.patch("etl.services.gobs_pg.habilitado", return_value=True), \
                mock.patch("etl.services.gobs_pg._conectar", return_value=Conn()):
            extraccion.leer("CALDAS", 2026)
        self.assertTrue(consultas)
        for q in consultas:
            self.assertIn("SELECT", q.upper())
            for palabra in ("INSERT", "UPDATE ", "DELETE", "DROP", "ALTER", "TRUNCATE", "CREATE"):
                self.assertNotIn(palabra, q.upper())
            self.assertNotIn("SELECT *", q.upper())

    def test_gobs_deshabilitado_no_conecta(self):
        from caracterizacion.services import extraccion
        with mock.patch("etl.services.gobs_pg.habilitado", return_value=False), \
                mock.patch("etl.services.gobs_pg._conectar") as conectar:
            with self.assertRaises(RuntimeError):
                extraccion.leer("CALDAS", 2026)
            conectar.assert_not_called()

    def test_error_de_gobs_queda_limpio(self):
        m = Municipio.objects.create(codigo="CALDAS", nombre="Caldas")
        with mock.patch("caracterizacion.services.extraccion.leer",
                        side_effect=RuntimeError("password=secreto host=db.interno /srv/app/x.py")):
            c = corte_srv.actualizar_desde_gobs(m)
        self.assertEqual(c.estado, CorteCaracterizacion.ERROR)
        self.assertNotIn("secreto", c.error)


class SensiblesYEstadosTests(BaseCorte):
    """Correcciones del 2026-12-10 tras la validación con datos reales (reproducidas con datos sintéticos)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.mc = Municipio.objects.create(codigo="MUNIC", nombre="Municipio C", tiene_procesos=True)
        d = sintetico.datos("Municipio C")
        # nombre con el documento escrito dentro (caso real en GOBS) y empresa con 2 sedes donde solo la 2.ª es 4711
        d["est"].loc[d["est"]["Id Establecimiento"] == 4.0, "Nombre del establecimiento"] = "Tienda 10.000.004 Café"
        d["rit"].loc[d["rit"]["id"] == 1, "ciiu_0"] = "4771 - Comercio al por menor de prendas de vestir"
        d["act"].loc[d["act"]["union"] == 101, "ciiu"] = "4771 - Comercio al por menor de prendas de vestir"
        cls.cc = corte_srv.crear_desde_datos(cls.mc, d, fuente="SINTETICO", fecha_corte=FC)
        cls.adm_c = _u("adminC", cls.mc, "ADMIN")

    def test_enmascarar_texto(self):
        self.assertEqual(motor.enmascarar_texto("Tienda 10.000.004 Café"), "Tienda ***0004 Café")
        self.assertEqual(motor.enmascarar_texto("Almacén 2000"), "Almacén 2000")
        self.assertEqual(motor.enmascarar_texto(None), None)

    def test_detalle_sin_sensibles_no_revela_documento_en_nombres(self):
        self.client.force_login(self.adm_c)
        r = self.client.get(reverse("caracterizacion_detalle"), {"q": "Tienda"})
        self.assertNotIn("10000004", r.content.decode())
        self.assertNotIn("10.000.004", r.content.decode())

    def test_busqueda_por_documento_sin_sensibles_no_confirma(self):
        self.client.force_login(self.adm_c)
        self.assertEqual(self.client.get(reverse("caracterizacion_detalle"), {"q": "900000003"}).json()["total"],
                         self.client.get(reverse("caracterizacion_detalle")).json()["total"])
        self.client.force_login(self.sa)
        self.assertEqual(self.client.get(reverse("caracterizacion_detalle"),
                                         {"q": "900000003", "municipio": "MUNIC"}).json()["total"], 1)

    def test_excel_sin_sensibles_no_contiene_documentos_en_ninguna_parte(self):
        import re as _re
        docs = set(self.cc.registros.exclude(documento="").values_list("documento", flat=True))
        contenido, _, _ = excel.generar(self.cc, {}, "establecimientos", [h for h, _ in excel.HOJAS], "completo",
                                        sensibles=False, con_detalle=True)
        z = zipfile.ZipFile(io.BytesIO(contenido))
        texto = " ".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist())
        self.assertFalse(set(_re.findall(r"\d{5,15}", texto)) & docs)
        self.assertFalse(any("pivotCacheRecords" in n for n in z.namelist()))   # la caché no guarda registros

    def test_html_de_candidatos_sin_documento_completo(self):
        self.client.force_login(self.adm_c)
        html = self.client.get(reverse("caracterizacion_clasificaciones")).content.decode()
        self.assertIn("car-proponer", html)
        self.assertNotIn("800123456", html)

    def test_proponer_desde_candidato_por_id_registro(self):
        self.client.force_login(self.adm_c)
        self.client.post(reverse("caracterizacion_clasificaciones"),
                         {"id_registro": "2", "categoria": "GRAN_SUPERFICIE", "motivo": "m", "evidencia": "e", "fuente": "f"})
        c = ClasificacionComercial.objects.get(municipio=self.mc)
        self.assertEqual((c.documento, c.id_registro, c.estado), ("800123456", "", "SUGERIDA"))

    def test_cinco_estados_comerciales(self):
        k = motor.calcular(self.cc, {})["kpi"]
        self.assertEqual((k["comercial_candidatos"], k["comercial_pendientes"], k["comercial_rechazadas"]), (1, 0, 0))
        ClasificacionComercial.objects.create(municipio=self.mc, documento="800123456", categoria="GRAN_SUPERFICIE",
                                              motivo="m", evidencia="e", fuente="f", solicitado_por=self.adm_c)
        ClasificacionComercial.objects.create(municipio=self.mc, documento="800123456", categoria="CADENA", estado="RECHAZADA",
                                              motivo="m", evidencia="e", fuente="f", solicitado_por=self.adm_c,
                                              decidido_por=self.sa)
        k = motor.calcular(self.cc, {})["kpi"]
        self.assertEqual(k["comercial_pendientes"], 1)
        self.assertEqual(k["comercial_rechazadas"], 1)
        self.assertEqual(k["comercial_total"], 0)            # nada confirmado
        com = {x["clave"]: x for x in motor.calcular(self.cc, {})["dist"]["comercial"]}
        self.assertEqual(com["GRAN_SUPERFICIE"]["candidatos_empresas"], 0)   # ya propuesta: no es candidata
        self.assertEqual(com["GRAN_SUPERFICIE"]["pendientes_empresas"], 1)
        self.assertEqual(com["GRAN_FORMATO"]["candidatos_empresas"], 1)
        self.assertIsNotNone(k["comercial_sin_info"])

    def test_candidatos_de_otra_sede_no_se_pierden_en_la_base_comercial(self):
        # la 1.ª fila del documento (4771) no es candidata a gran superficie; la 2.ª (4711) sí
        contenido, _, _ = excel.generar(self.cc, {}, "establecimientos", ["resumen"], "dinamicas")
        ws = load_workbook(io.BytesIO(contenido))["BD_Comercial"]
        cats = [r[1] for r in ws.iter_rows(min_row=2, values_only=True) if r[2] == "Candidata (sugerida por el sistema)"]
        self.assertIn("Gran superficie", cats)

    def test_historial_de_la_clasificacion(self):
        self.client.force_login(self.adm_c)
        self.client.post(reverse("caracterizacion_clasificaciones"),
                         {"id_registro": "2", "categoria": "CADENA", "motivo": "m", "evidencia": "e", "fuente": "f"})
        html = self.client.get(reverse("caracterizacion_clasificaciones")).content.decode()
        self.assertIn("clasificacion_propuesta", html)
        self.assertIn("Doble validación no disponible", html)   # un solo usuario del municipio


class CatalogoGastronomiaDecisionTests(TestCase):
    """C3 (2026-12-10): panaderías sí, bares no; el catálogo general queda validado."""

    def test_panaderias_si_bares_no_y_validado(self):
        from caracterizacion.services.motor import catalogo_gastro
        cat = catalogo_gastro(None)
        self.assertTrue(cat["1081"].incluida)
        self.assertFalse(cat["5630"].incluida)
        self.assertTrue(all(c.estado_validacion == ClasificacionActividad.VALIDADA for c in cat.values()))
