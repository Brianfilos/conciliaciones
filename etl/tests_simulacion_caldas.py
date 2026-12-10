"""Homologación comparativa y simulación de correcciones (Caldas DYP).
La simulación no escribe en la base, no cambia la parametrización y no exporta."""
import io
import shutil
import tempfile

import openpyxl
import pandas as pd
from django.core.files.base import ContentFile
from django.test import override_settings

from accounts.models import CustomUser
from etl.models import DetalleCXC, EncabezadoCXC, Ejecucion, InsumoDefinicion, InsumoEjecucion, Proceso
from etl.services import cuadre_caldas as cc
from etl.services import simulacion_caldas as sc
from etl.services.motor import MotorETL
from etl.tests_caldas_dyp import ACT_CIIU, ACT_VAL, Base, declaracion, procesar
from muni.models import CIIUMunicipio, Municipio

MEDIA = tempfile.mkdtemp(prefix="cuadra_sim_")


def _xlsx(df):
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class SimulacionTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        copa = Municipio.objects.create(codigo="COPACABANA", nombre="Copacabana")
        CIIUMunicipio.objects.create(municipio=copa, codigo="7110", tipo="SERVICIOS")
        cls.p = Proceso.objects.create(municipio=cls.m, codigo="DECLAREYPAGUE", nombre="Declare y pague")
        cls.u = CustomUser.objects.create_user("cal_sim", "s@x.co", "x", municipio=cls.m, rol="ADMIN")
        cls.op = CustomUser.objects.create_user("op_sim", "o@x.co", "x", municipio=cls.m, rol="OPERADOR")
        otro = Municipio.objects.create(codigo="ENVIGADO", nombre="Envigado")
        cls.otro = CustomUser.objects.create_user("env_sim", "e@x.co", "x", municipio=otro, rol="ADMIN")
        cls.defs = {c: InsumoDefinicion.objects.create(proceso=cls.p, nombre=c, nombre_campo=c)
                    for c in ("declaraciones", "actividades")}

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def cargar(self):
        decs = [declaracion("1", **{"20": 1000}),                      # cuadra
                declaracion("2", **{"20": 7000}),                      # CIIU 7110 sin clasificar
                declaracion("3", **{"20": 900, "29": 400})]            # anticipo r29 sin código
        acts = pd.DataFrame([{"Consecutivo": 1, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000},
                             {"Consecutivo": 2, ACT_CIIU: "7110-Arquitectura", ACT_VAL: 7000},
                             {"Consecutivo": 3, ACT_CIIU: "4711-Comercio", ACT_VAL: 600},
                             {"Consecutivo": 3, ACT_CIIU: "6201-Software", ACT_VAL: 300}],
                            columns=["Consecutivo", ACT_CIIU, ACT_VAL])
        e = Ejecucion.objects.create(proceso=self.p, usuario=self.u)
        rutas = {}
        for campo, df in (("declaraciones", pd.DataFrame(decs)), ("actividades", acts)):
            ie = InsumoEjecucion.objects.create(ejecucion=e, insumo_def=self.defs[campo],
                                                archivo=ContentFile(_xlsx(df), name=f"{campo}.xlsx"),
                                                nombre_original=f"{campo}.xlsx")
            rutas[campo] = ie.archivo.path
        MotorETL(e).ejecutar(rutas, {})
        e.refresh_from_db()
        self.assertEqual(e.estado, "COMPLETADO", e.error_log)
        return e

    def test_procesador_sin_simulacion_no_cambia(self):
        enc, det = procesar(self.m, [declaracion("1", **{"20": 1000, "29": 200})],
                            [{"Consecutivo": 1, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000}])
        self.assertFalse(det["codigo_concepto"].str.startswith("SIM-").any())
        self.assertEqual(enc.iloc[0]["datos_extra"]["cuadre"]["estado"], cc.PEND_HOMOLOGACION)

    def test_simulacion_masiva_no_persiste_y_mide(self):
        self.cargar()
        antes_enc = list(EncabezadoCXC.objects.values_list("consecutivo_cxc", "datos_extra"))
        antes_det = DetalleCXC.objects.count()
        antes_ciiu = CIIUMunicipio.objects.filter(municipio=self.m).count()
        r = sc.simular(self.p)
        res = {x["p"]["id"]: x["r"] for x in r["propuestas"]}
        self.assertEqual((res["CIIU-7110"]["afectados"], res["CIIU-7110"]["cuadrados_despues"]), (1, 1))
        fila = res["CIIU-7110"]["filas"][0]
        self.assertEqual(fila["cambios"], {"OCC-046": 7000.0})
        self.assertEqual((res["R29"]["afectados"], res["R29"]["cuadrados_despues"]), (1, 1))
        r29 = res["R29"]["filas"][0]["cambios"]
        self.assertEqual(sum(r29.values()), -400)                        # reparto por tipo, negativo
        self.assertEqual(set(r29), {"SIM-R29-C", "SIM-R29-S"})
        self.assertEqual(r["combinada"]["cuadrados_despues"], 3)
        # nada cambió en la base ni en la parametrización
        self.assertEqual(list(EncabezadoCXC.objects.values_list("consecutivo_cxc", "datos_extra")), antes_enc)
        self.assertEqual(DetalleCXC.objects.count(), antes_det)
        self.assertEqual(CIIUMunicipio.objects.filter(municipio=self.m).count(), antes_ciiu)
        self.assertFalse(DetalleCXC.objects.filter(codigo_concepto__startswith="SIM-").exists())

    def test_simulacion_individual(self):
        self.cargar()
        r = sc.simular_radicado(self.p, "2", "CIIU-7110")
        self.assertEqual(r["antes"]["cuadre"]["estado"], cc.PEND_HOMOLOGACION)
        self.assertEqual(r["despues"]["cuadre"]["estado"], cc.CUADRADO)
        self.assertIn("no está en la última carga", sc.simular_radicado(self.p, "999", "CIIU-7110")["error"])
        self.assertIn("error", sc.simular_radicado(self.p, "2", "HC8"))

    def test_sin_insumos_no_simula(self):
        self.assertIn("error", sc.simular(self.p))

    def test_pantalla_soluciones_excel_y_permisos(self):
        self.cargar()
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/cuadre/{self.p.id}/soluciones/?simular=1")
        self.assertContains(r, "Soluciones sugeridas")
        self.assertContains(r, "Candidata con alta confianza")
        self.assertContains(r, "1 de 1 cuadrarían")
        r = self.client.get(f"/etl/cuadre/{self.p.id}/soluciones/?format=excel")
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Resumen ejecutivo", "Comparación CIIU", "Comparación conceptos SAIMYR",
                                         "Reglas equivalentes", "Inconsistencias agrupadas", "Soluciones propuestas",
                                         "Simulación antes y después", "Radicados que se resolverían",
                                         "Radicados pendientes", "Decisiones para aprobación"])
        filas = [[c.value for c in row] for row in wb["Comparación CIIU"].iter_rows(min_row=2)]
        self.assertEqual(filas[0][0], "7110")
        self.assertIn("SERVICIOS", filas[0][7])          # Copacabana
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(f"/etl/cuadre/{self.p.id}/soluciones/").status_code, 302)

    def test_solicitar_validacion_solo_registra(self):
        from auditoria.models import EventoAuditoria
        self.client.force_login(self.op)
        r = self.client.post(f"/etl/cuadre/{self.p.id}/solicitar-validacion/", {"propuesta": "CIIU-7110"})
        self.assertEqual(r.status_code, 302)
        ev = EventoAuditoria.objects.get(accion="solicitar_validacion")
        from etl.models import Homologacion
        self.assertEqual(Homologacion.objects.get().estado, "SOLICITADA")
        self.assertEqual(ev.detalle["propuesta"], "CIIU-7110")
        self.assertFalse(CIIUMunicipio.objects.filter(municipio=self.m, codigo="7110").exists())

    def test_causas_se_agrupan_por_clave_estable(self):
        from etl.services import homologacion_caldas as hc
        self.cargar()
        claves = {g["clave"] for g in hc.agrupar(self.p)}
        self.assertEqual(claves, {"CIIU-7110", "R29"})


@override_settings(MEDIA_ROOT=MEDIA)
class DetalleRadicadoTests(SimulacionTests):
    """Pestañas del detalle, simulación individual, consulta GOBS de solo lectura y reproceso."""

    # no repetir las pruebas heredadas
    test_procesador_sin_simulacion_no_cambia = test_simulacion_masiva_no_persiste_y_mide = None
    test_simulacion_individual = test_sin_insumos_no_simula = test_pantalla_soluciones_excel_y_permisos = None
    test_solicitar_validacion_solo_registra = test_causas_se_agrupan_por_clave_estable = None

    def url(self, c="2"):
        return f"/etl/cuadre/{self.p.id}/{c}/"

    def test_pestanas_y_simulacion_no_persiste(self):
        from auditoria.models import EventoAuditoria
        self.cargar()
        self.client.force_login(self.u)
        r = self.client.get(self.url())
        for t in ("Diagnóstico", "Declaración en GOBS", "Comparación de fuentes", "Actividades económicas",
                  "Conceptos SAIMYR", "Historial y trazabilidad", "Simular corrección", "Candidata con alta confianza"):
            self.assertContains(r, t)
        antes = list(DetalleCXC.objects.values_list("codigo_concepto", "valor_total"))
        r = self.client.get(self.url() + "?simular=CIIU-7110")
        self.assertContains(r, "Resultado simulado")
        self.assertContains(r, "OCC-046")
        self.assertContains(r, "no se guardó nada")
        self.assertEqual(list(DetalleCXC.objects.values_list("codigo_concepto", "valor_total")), antes)
        self.assertTrue(EventoAuditoria.objects.filter(accion="simular_correccion", objeto_repr="Radicado 2").exists())

    def test_gobs_deshabilitado_no_conecta(self):
        from unittest import mock
        self.cargar()
        self.client.force_login(self.u)
        with mock.patch("etl.services.gobs_pg._conectar") as con:
            r = self.client.get(self.url() + "?gobs=1")
        con.assert_not_called()
        self.assertContains(r, "deshabilitada en este entorno")

    def test_gobs_vista_parcial(self):
        from unittest import mock
        from etl.services import detalle_radicado as dr
        dec = pd.DataFrame([declaracion("2", **{"20": 7000})]).drop(columns=[c for c in declaracion("2") if "26" in str(c)][:1])
        with mock.patch("etl.services.gobs_pg.fuente_para", return_value=object()), \
             mock.patch("etl.services.gobs_pg.cargar", return_value=({"declaraciones": dec}, {"datos_al": "hoy"})) as cg:
            r = dr.consultar_gobs(self.p, "2")
        cg.assert_called_once()
        self.assertEqual(cg.call_args.kwargs["consecutivos"], ["2"])
        self.assertTrue(r["disponible"])
        with mock.patch("etl.services.gobs_pg.fuente_para", return_value=object()), \
             mock.patch("etl.services.gobs_pg.cargar", side_effect=RuntimeError("password=secreto host=10.0.0.1")):
            r = dr.consultar_gobs(self.p, "2")
        self.assertFalse(r["disponible"])
        self.assertNotIn("secreto", r["mensaje"])

    def test_reproceso_individual_con_antes_y_despues(self):
        from auditoria.models import EventoAuditoria
        e1 = self.cargar()
        n_enc = EncabezadoCXC.objects.count()
        self.client.force_login(self.u)
        r = self.client.post(self.url() + "reprocesar/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(EncabezadoCXC.objects.count(), n_enc)              # no duplica
        ev = EventoAuditoria.objects.get(accion="reprocesar_radicado", resultado="OK")
        self.assertEqual(ev.detalle["antes"]["estado"], ev.detalle["despues"]["estado"])
        self.assertEqual(ev.detalle["origen_datos"], "ARCHIVO")
        self.assertTrue(InsumoEjecucion.objects.filter(ejecucion=e1).exists())   # no borra la carga completa
        self.assertContains(self.client.get(self.url() + "?tab=historial"), "Correcciones (antes y después)")

    def test_reproceso_solo_admin(self):
        from auditoria.models import EventoAuditoria
        self.cargar()
        self.client.force_login(self.op)
        self.client.post(self.url() + "reprocesar/")
        self.assertTrue(EventoAuditoria.objects.filter(accion="reprocesar_radicado", resultado="DENEGADO").exists())
        self.assertFalse(EventoAuditoria.objects.filter(accion="reprocesar_radicado", resultado="OK").exists())


@override_settings(MEDIA_ROOT=MEDIA)
class HomologacionFlujoTests(SimulacionTests):
    """Solicitar → aprobar / rechazar → aplicar, con permisos, evidencia y reproceso."""

    test_procesador_sin_simulacion_no_cambia = test_simulacion_masiva_no_persiste_y_mide = None
    test_simulacion_individual = test_sin_insumos_no_simula = test_pantalla_soluciones_excel_y_permisos = None
    test_solicitar_validacion_solo_registra = test_causas_se_agrupan_por_clave_estable = None

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from muni.models import ConceptoMunicipio
        cls.sa = CustomUser.objects.create_user("sa_h", "sa@x.co", "x", rol="SUPERADMIN")
        for c in ("OCC-201", "OCC-202", "OCC-203"):
            ConceptoMunicipio.objects.create(municipio=cls.m, codigo=c, descripcion=f"Anticipo {c}")

    def solicitar(self, pid, quien=None):
        self.client.force_login(quien or self.op)
        self.client.post(f"/etl/cuadre/{self.p.id}/solicitar-validacion/", {"propuesta": pid})
        from etl.models import Homologacion
        return Homologacion.objects.get(propuesta=pid)

    def url(self, h):
        return f"/administracion/homologaciones/{h.pk}/"

    def test_ciiu_aprobado_aplicado_y_reprocesado(self):
        from auditoria.models import EventoAuditoria
        from etl.models import Homologacion
        self.cargar()
        h = self.solicitar("CIIU-7110")
        self.assertEqual(self.solicitar("CIIU-7110").pk, h.pk)                       # no duplica abiertas
        # el administrador municipal no aprueba
        self.client.force_login(self.u)
        self.assertEqual(self.client.post(self.url(h), {"accion": "aprobar"}).status_code, 403)
        self.client.force_login(self.sa)
        self.client.post(self.url(h), {"accion": "aprobar", "tipo": "SERVICIOS", "evidencia": "corta"})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.SOLICITADA)                        # evidencia insuficiente
        self.client.post(self.url(h), {"accion": "aprobar", "tipo": "SERVICIOS", "tarifa": "10",
                                       "evidencia": "Acuerdo municipal 0XX: actividades de arquitectura son servicios."})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.APROBADA)
        self.assertFalse(CIIUMunicipio.objects.filter(municipio=self.m, codigo="7110").exists())   # aprobar no aplica
        self.assertEqual(sc.POR_ID["CIIU-7110"]["confianza"], h.confianza)
        self.client.post(self.url(h), {"accion": "aplicar"})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.APLICADA)
        o = CIIUMunicipio.objects.get(municipio=self.m, codigo="7110")
        self.assertEqual((o.tipo, str(o.tarifa)), ("SERVICIOS", "10.0000"))
        self.assertEqual((h.resultado["radicados"], h.resultado["cuadrados_despues"]), (1, 1))
        enc = EncabezadoCXC.objects.get(proceso=self.p, consecutivo_cxc="2")
        self.assertEqual(enc.datos_extra["cuadre"]["estado"], cc.CUADRADO)
        for acc in ("solicitar_validacion", "aprobar", "aplicar"):
            self.assertTrue(EventoAuditoria.objects.filter(modulo="homologaciones", accion=acc).exists(), acc)
        self.assertTrue(EventoAuditoria.objects.filter(modulo="ciiu", accion="crear", objeto_repr="7110").exists())

    def test_renglon_exige_codigos_existentes_y_se_aplica_en_el_procesador(self):
        from etl.models import Homologacion
        self.cargar()
        h = self.solicitar("R29")
        self.client.force_login(self.sa)
        ev = "Resolución de Hacienda: el anticipo del año anterior se descuenta por tipo de actividad."
        self.client.post(self.url(h), {"accion": "aprobar", "signo": "-1", "reparto": "on", "codigo_I": "INVENTADO",
                                       "codigo_C": "OCC-202", "codigo_S": "OCC-203", "evidencia": ev})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.SOLICITADA)                        # no inventa códigos
        self.client.post(self.url(h), {"accion": "aprobar", "signo": "-1", "reparto": "on", "codigo_I": "OCC-201",
                                       "codigo_C": "OCC-202", "codigo_S": "OCC-203", "evidencia": ev})
        self.client.post(self.url(h), {"accion": "aplicar"})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.APLICADA)
        conceptos = set(DetalleCXC.objects.filter(encabezado__consecutivo_cxc="3").values_list("codigo_concepto", flat=True))
        self.assertTrue({"OCC-202", "OCC-203"} <= conceptos)
        self.assertFalse(any(c.startswith("SIM-") for c in conceptos))
        self.client.post(self.url(h), {"accion": "revertir", "observaciones": "Se revierte para revisar la norma."})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.REVERTIDA)

    def test_rechazo_con_motivo(self):
        from etl.models import Homologacion
        h = self.solicitar("CIIU-0002")
        self.client.force_login(self.sa)
        self.client.post(self.url(h), {"accion": "rechazar", "observaciones": "x"})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.SOLICITADA)
        self.client.post(self.url(h), {"accion": "rechazar", "observaciones": "Registro de prueba, no es una actividad real."})
        h.refresh_from_db()
        self.assertEqual(h.estado, Homologacion.RECHAZADA)

    def test_otro_municipio_no_ve_la_homologacion(self):
        h = self.solicitar("CIIU-7110")
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(self.url(h)).status_code, 403)
