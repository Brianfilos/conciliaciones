"""Reporte de errores de procesamiento: clasificación, historial, estados, pantalla, Excel y
Auditoría → Errores. Errores simulados; sin GOBS, SOFINET ni correo."""
import io
import zipfile
from unittest import mock

import openpyxl
import pandas as pd
from django.test import TestCase

from accounts.models import CustomUser
from etl.models import EncabezadoCXC, Ejecucion, IncidenciaEjecucion as IE, Proceso
from etl.services import reporte_errores as rep
from etl.services.motor import MotorETL
from etl.services.sofinet_bot import SofinetError
from etl.tests_caldas_dyp import ACT_CIIU, ACT_VAL, Base, declaracion
from muni.models import Municipio


class ClasificacionTests(TestCase):
    def test_categorias(self):
        casos = [
            (SofinetError("SOFINET no respondió"), "CONEXION_SOFINET"),
            (zipfile.BadZipFile("File is not a zip file"), "ARCHIVO_INCORRECTO"),
            (ValueError("Excel file format cannot be determined"), "ARCHIVO_INCORRECTO"),
            (pd.errors.EmptyDataError("No columns to parse"), "ESTRUCTURA_INVALIDA"),
            (KeyError("Consecutivo"), "COLUMNAS_FALTANTES"),
            (ValueError("Faltan columnas en las declaraciones: ['x']"), "COLUMNAS_FALTANTES"),
            (NotImplementedError("No hay procesador"), "INTERNO"),
            (ValueError("could not convert string to float: 'abc'"), "DATOS_INVALIDOS"),
            (RuntimeError("algo raro"), "PROCESAMIENTO_ETL"),
        ]
        for exc, cat in casos:
            self.assertEqual(rep.clasificar(exc), cat, exc)
        from django.db import IntegrityError
        self.assertEqual(rep.clasificar(IntegrityError("dup")), "BASE_DATOS")
        tb = 'Traceback...\n  File "etl/services/gobs_pg.py", line 189\npsycopg2.OperationalError: timeout'
        self.assertEqual(rep.clasificar(None, tb), "CONEXION_GOBS")

    def test_limpiar_quita_rutas_credenciales_y_sql(self):
        t = rep._limpiar(r"Faltan columnas en C:\srv\app\x.xlsx password=abc SELECT * FROM t. Columnas disponibles: [a]")
        self.assertNotIn("srv", t)
        self.assertNotIn("abc", t)
        self.assertNotIn("SELECT", t)
        self.assertNotIn("disponibles", t)


class FalloTotalTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.p = Proceso.objects.create(municipio=cls.m, codigo="DECLAREYPAGUE", nombre="Declare y pague")
        cls.u = CustomUser.objects.create_user("cal_rep", "r@x.co", "x", municipio=cls.m, rol="ADMIN")
        cls.su = CustomUser.objects.create_superuser("soporte", "s@x.co", "x")
        cls.otro_m = Municipio.objects.create(codigo="ENVIGADO", nombre="Envigado")
        cls.otro = CustomUser.objects.create_user("env_rep", "e@x.co", "x", municipio=cls.otro_m, rol="ADMIN")

    def fallar(self):
        e = Ejecucion.objects.create(proceso=self.p, usuario=self.u)
        with mock.patch("etl.services.motor.MotorETL._get_processor",
                        side_effect=ValueError(r"Faltan columnas: ['20.'] en C:\datos\x.xlsx. Columnas disponibles: [a, b]")):
            MotorETL(e).ejecutar({}, {})
        e.refresh_from_db()
        return e

    def test_fallo_queda_con_incidencia_y_resultado_fallido(self):
        e = self.fallar()
        self.assertEqual(e.estado, "ERROR")
        x = e.incidencias.get()
        self.assertEqual((x.categoria, x.severidad), ("COLUMNAS_FALTANTES", "CRITICO"))
        self.assertIn("Traceback", x.detalle_tecnico)
        self.assertNotIn("datos", x.descripcion)
        self.assertEqual(rep.resultado(e), rep.FALLIDO)
        self.assertEqual(e.resumen["resultado"], rep.FALLIDO)

    def test_status_y_pantalla_no_exponen_traceback(self):
        e = self.fallar()
        self.client.force_login(self.u)
        j = self.client.get(f"/etl/status/{e.pk}/").json()
        self.assertNotIn("error", j)
        self.assertEqual(j["resultado_url"], f"/etl/ejecucion/{e.pk}/")
        r = self.client.get(j["resultado_url"])
        self.assertContains(r, "Fallido")
        self.assertContains(r, "Descargar reporte de errores")
        self.assertContains(r, "Columnas faltantes")
        self.assertNotContains(r, "Traceback")
        self.assertNotContains(r, "C:\\datos")
        self.client.force_login(self.su)  # soporte técnico sí ve el detalle
        self.assertContains(self.client.get(j["resultado_url"]), "Detalle técnico")

    def test_reporte_disponible_sin_registros_procesados(self):
        e = self.fallar()
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/ejecucion/{e.pk}/reporte-errores/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(f"REPORTE_ERRORES_CALDAS_DECLAREYPAGUE_", r["Content-Disposition"])
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Resumen de ejecución", "Detalle de errores", "Diagnóstico"])
        self.assertEqual(wb["Detalle de errores"].max_row, 2)
        textos = " ".join(str(c.value) for row in wb.worksheets[0].iter_rows() for c in row if c.value)
        self.assertIn("Fallido", textos)
        self.assertNotIn("Traceback", " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value))

    def test_aislamiento_municipal(self):
        e = self.fallar()
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(f"/etl/ejecucion/{e.pk}/").status_code, 302)
        self.assertEqual(self.client.get(f"/etl/ejecucion/{e.pk}/reporte-errores/").status_code, 302)
        r = self.client.get("/auditoria/?tab=errores")
        self.assertNotContains(r, f'href="/etl/ejecucion/{e.pk}/"')

    def test_auditoria_errores_filtra_y_enlaza(self):
        e = self.fallar()
        self.client.force_login(self.u)
        r = self.client.get(f"/auditoria/?tab=errores&tipo=COLUMNAS_FALTANTES&proceso={self.p.id}")
        self.assertContains(r, f'href="/etl/ejecucion/{e.pk}/reporte-errores/"')
        r = self.client.get("/auditoria/?tab=errores&tipo=CIIU_NO_HOMOLOGADO")
        self.assertNotContains(r, f'href="/etl/ejecucion/{e.pk}/reporte-errores/"')
        r = self.client.get(f"/auditoria/?tab=errores&ejecucion={e.pk}")
        self.assertContains(r, f"solo la ejecución #{e.pk}")

    def test_descarga_fallida_de_sofinet_queda_en_auditoria_sin_crear_ejecucion(self):
        from auditoria.models import EventoAuditoria
        from etl.management.commands.actualizar_sofinet import _registrar_descarga_fallida
        m = Municipio.objects.create(codigo="ESTRELLA", nombre="Estrella")
        _registrar_descarga_fallida(m, self.u, SofinetError(r"no respondió C:\bot\x.csv password=abc"))
        self.assertFalse(Ejecucion.objects.filter(proceso__municipio=m).exists())
        ev = EventoAuditoria.objects.get(accion="descarga_sofinet")
        self.assertEqual(ev.detalle["categoria"], "CONEXION_SOFINET")
        self.assertNotIn("abc", str(ev.detalle))
        self.assertNotIn("x.csv", ev.detalle["tecnico"])


class InconsistenciasTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.p = Proceso.objects.create(municipio=cls.m, codigo="DECLAREYPAGUE", nombre="Declare y pague")
        cls.u = CustomUser.objects.create_user("cal_inc", "i@x.co", "x", municipio=cls.m, rol="ADMIN")

    def correr(self, decs, acts):
        """Corre el motor real con DataFrames en lugar de archivos."""
        e = Ejecucion.objects.create(proceso=self.p, usuario=self.u)
        archivos = {"declaraciones": pd.DataFrame(decs),
                    "actividades": pd.DataFrame(acts, columns=["Consecutivo", ACT_CIIU, ACT_VAL])}
        MotorETL(e).ejecutar(archivos, {})
        e.refresh_from_db()
        return e

    def test_con_advertencias_y_duplicados_no_son_error(self):
        decs = [declaracion("1", **{"20": 1000}), declaracion("2", **{"20": 7000}), declaracion("3", **{"20": 500, "32": 100})]
        acts = [{"Consecutivo": 1, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000},
                {"Consecutivo": 2, ACT_CIIU: "7110-Arquitectura", ACT_VAL: 7000},
                {"Consecutivo": 3, ACT_CIIU: "4711-Comercio", ACT_VAL: 500}]
        e = self.correr(decs, acts)
        self.assertEqual(e.estado, "COMPLETADO", e.error_log)
        self.assertEqual(rep.resultado(e), rep.ADVERTENCIAS)
        cats = {x.categoria for x in e.incidencias.all()}
        self.assertEqual(cats, {"CIIU_NO_HOMOLOGADO", "SAIMYR_FALTANTE"})
        x = e.incidencias.get(categoria="SAIMYR_FALTANTE")
        self.assertEqual((x.radicado, x.campo, float(x.valor_recibido)), ("3", "Renglón 32", 100.0))
        self.assertEqual(rep.conteos(e)["con_inconsistencias"], 2)

        # Reproceso: el radicado 3 ya existía (no es error). Si se corrige 7110, queda «corregido».
        from muni.models import CIIUMunicipio
        CIIUMunicipio.objects.create(municipio=self.m, codigo="7110", tipo="SERVICIOS")
        e2 = self.correr(decs[:2], acts[:2])
        self.assertEqual(e2.registros_duplicados, 2)
        self.assertEqual(rep.resultado(e2), rep.SIN_NUEVOS)
        self.assertEqual(rep.corregidas(e), {"2"})
        self.assertEqual(IE.objects.filter(ejecucion=e).count(), 2)  # el historial se conserva

        self.client.force_login(self.u)
        r = self.client.get(f"/etl/ejecucion/{e.pk}/")
        self.assertContains(r, "Completado con advertencias")
        self.assertContains(r, "Corregido después")
        r = self.client.get(f"/etl/ejecucion/{e.pk}/?tipo=SAIMYR_FALTANTE")
        self.assertContains(r, "Renglón 32")
        self.assertNotContains(r, "Arquitectura")
        wb = openpyxl.load_workbook(io.BytesIO(self.client.get(f"/etl/ejecucion/{e.pk}/reporte-errores/").content))
        diag = [r[0].value for r in wb["Diagnóstico"].iter_rows(min_row=2, max_row=3)]
        self.assertIn("CIIU no homologados", diag)

    def test_completado_correctamente(self):
        e = self.correr([declaracion("9", **{"20": 1000})], [{"Consecutivo": 9, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000}])
        self.assertEqual(rep.resultado(e), rep.OK)
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/ejecucion/{e.pk}/")
        self.assertContains(r, "Completado correctamente")
        self.assertNotContains(r, "Descargar reporte de errores")
