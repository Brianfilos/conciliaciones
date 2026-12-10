"""Declare y Pague de Caldas: conceptos, control de cuadre y bloqueo de envío.

Pruebas unitarias e de integración local (base de pruebas). No usan GOBS ni red."""
from unittest import mock

import pandas as pd
from django.test import TestCase, override_settings

from accounts.models import CustomUser
from etl.models import DetalleCXC, EncabezadoCXC, Ejecucion, EnvioMunicipio, Proceso
from etl.services import cuadre_caldas as cc
from etl.services.caldas import ProcesadorCaldas
from muni.models import CIIUMunicipio, Municipio

R = {  # nombres de columna como vienen en declaraciones-general (y GOBS normalizado)
    "20": "20. Total Impuestos Industria y Comercio ($ COP)",
    "21": "21. Impuesto de Avisos y Tableros ($ COP)",
    "22": "22. Pago por unidades comerciales adicionales del sector financiero",
    "23": "23. Sobretasa Bomberil",
    "26": "26. Menos valor de exención o exoneración sobre el impuesto y no sobre los ingresos",
    "27": "27. Menos retenciones que le practicaron a favor de este municipio o distrito en este periodo",
    "28": "28. Menos autorretenciones practicadas a favor de este municipio o distrito en este periodo",
    "29": "29. Menos anticipo liquidado en el año anterior",
    "30": "30. ANTICIPO DEL AÑO SIGUIENTE (Si existe, liquide porcentaje)",
    "31": "31. Sanciones a declarar",
    "31v": "Digite valor sanciones a declarar",
    "32": "32. MENOS SALDO A FAVOR DEL PERIODO ANTERIOR SIN SOLICITUD DE DEVOLUCIÓN O COMPENSACIÓN",
    "33": "33. TOTAL SALDO A CARGO - Valor a pagar ($ COP)",
    "34": "34. TOTAL SALDO A FAVOR ($ COP)",
    "35": "35. VALOR A PAGAR ($ COP)",
    "36": "36. DESCUENTO POR PRONTO PAGO",
    "37": "37. INTERESES DE MORA",
    "38": "38. TOTAL A PAGAR (RENGLÓN 35-36+37)",
    "39": "39. Liquide el valor del pago voluntario",
    "40": "40. Total a pagar con pago voluntario",
}
ACT_CIIU = "Código según codificación municipal o distrital"
ACT_VAL = "Impuestos de industria y comercio"


def declaracion(consec, **v):
    """Una declaración coherente: calcula 33/34/35/38/40 a partir de los renglones dados,
    salvo que se pasen explícitos (para simular fuentes inconsistentes)."""
    g = lambda k: float(v.get(k, 0))
    base = (g("20") + g("21") + g("22") + g("23") - g("26") - g("27") - g("28") - g("29")
            + g("30") + g("31v") - g("32"))
    r33 = v.get("33", max(base, 0))
    r34 = v.get("34", max(-base, 0))
    r35 = v.get("35", r33)
    r38 = v.get("38", r35 - g("36") + g("37"))
    r40 = v.get("40", r38 + g("39"))
    fila = {"Consecutivo": consec, "Año Gravable": 2025, "Estado Pago": v.get("estado", "✓ Pago realizado"),
            "Razon Social": "Contribuyente de prueba", "Naturaleza jurídica": "Jurídica",
            "Tipo de documento": "NIT", "Número de documento": "900000001"}
    for k, col in R.items():
        fila[col] = {"33": r33, "34": r34, "35": r35, "38": r38, "40": r40}.get(k, v.get(k, 0))
    fila[R["31"]] = v.get("tipo_sancion", "Ninguna")
    return fila


def procesar(municipio, decs, acts):
    dec = pd.DataFrame(decs)
    act = pd.DataFrame(acts, columns=["Consecutivo", ACT_CIIU, ACT_VAL])
    return ProcesadorCaldas("DECLAREYPAGUE", {"declaraciones": dec, "actividades": act}, municipio).procesar()


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.m = Municipio.objects.create(codigo="CALDAS", nombre="Caldas", tiene_procesos=True)
        CIIUMunicipio.objects.create(municipio=cls.m, codigo="4711", tipo="COMERCIAL")
        CIIUMunicipio.objects.create(municipio=cls.m, codigo="1011", tipo="INDUSTRIAL")
        CIIUMunicipio.objects.create(municipio=cls.m, codigo="6201", tipo="SERVICIOS")

    def cuadre(self, enc, consec):
        return enc.set_index("consecutivo_cxc").loc[consec, "datos_extra"]["cuadre"]

    def conceptos(self, det, consec):
        """Suma por (concepto, centro): el motor también acumula filas repetidas al guardar."""
        out = {}
        for r in det[det.consecutivo_cxc == consec].itertuples():
            k = (r.codigo_concepto, r.centro_costo)
            out[k] = out.get(k, 0.0) + float(r.valor_total)
        return out


class ConceptosYCuadreTests(Base):
    def test_declaracion_completa_cuadra(self):
        enc, det = procesar(self.m, [declaracion(1, **{"20": 1000, "21": 150, "23": 20, "27": 100})],
                            [{"Consecutivo": 1, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000}])
        self.assertEqual(self.conceptos(det, "1"), {
            ("OCC-0047", "C"): 1000, ("69", ""): 150, ("OCC-051", ""): 20, ("OCC-993", ""): -100})
        c = self.cuadre(enc, "1")
        self.assertEqual(c["estado"], cc.CUADRADO)
        self.assertEqual(c["esperado"], 1070)
        self.assertEqual(c["diferencia"], 0)

    def test_saldo_a_favor_anterior_r32_queda_pendiente_sin_inventar_codigo(self):
        """Caso tipo radicado 2248: el r32 no tiene código SAIMYR confirmado."""
        enc, det = procesar(self.m, [declaracion(2248, **{"20": 1000, "21": 100, "28": 500, "32": 300})],
                            [{"Consecutivo": 2248, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000}])
        conceptos = self.conceptos(det, "2248")
        self.assertNotIn("32", {k[0] for k in conceptos})
        self.assertEqual(sum(conceptos.values()), 600)           # sin el r32
        c = self.cuadre(enc, "2248")
        self.assertEqual(c["estado"], cc.PEND_HOMOLOGACION)
        self.assertEqual(c["renglones_sin_concepto"], {"32": 300})
        self.assertEqual(c["esperado"], 300)
        self.assertEqual(c["diferencia"], 300)                    # positiva: se enviaría de más

    def test_anticipo_r29_y_exoneracion_r26_pendientes(self):
        enc, _ = procesar(self.m, [declaracion(1598, **{"20": 3000, "29": 1000, "26": 50})],
                          [{"Consecutivo": 1598, ACT_CIIU: "4711", ACT_VAL: 3000}])
        c = self.cuadre(enc, "1598")
        self.assertEqual(c["estado"], cc.PEND_HOMOLOGACION)
        self.assertEqual(c["renglones_sin_concepto"], {"26": 50, "29": 1000})

    def test_anticipo_siguiente_r30_no_se_carga_al_ica(self):
        """Antes, el ajuste a r40 metía el r30 (+) dentro del ICA. Ahora queda pendiente."""
        enc, det = procesar(self.m, [declaracion(5, **{"20": 1000, "30": 400})],
                            [{"Consecutivo": 5, ACT_CIIU: "4711", ACT_VAL: 1000}])
        self.assertEqual(self.conceptos(det, "5"), {("OCC-0047", "C"): 1000})
        c = self.cuadre(enc, "5")
        self.assertEqual(c["estado"], cc.PEND_HOMOLOGACION)
        self.assertEqual(c["diferencia"], -400)                   # negativa: se enviaría de menos

    def test_ciiu_sin_clasificar_no_se_descarta_en_silencio(self):
        enc, det = procesar(self.m, [declaracion(316, **{"20": 440000})],
                            [{"Consecutivo": 316, ACT_CIIU: "7110-Arquitectura", ACT_VAL: 440000}])
        self.assertEqual(self.conceptos(det, "316"), {})
        c = self.cuadre(enc, "316")
        self.assertEqual(c["estado"], cc.PEND_HOMOLOGACION)
        self.assertEqual(c["ciiu_pendientes"], [{"codigo": "7110", "valor": 440000.0}])
        self.assertEqual(c["diferencia"], -440000)

    def test_ciiu_sin_clasificar_mezclado_no_se_reparte_en_otro_concepto(self):
        enc, det = procesar(self.m, [declaracion(7, **{"20": 1500})], [
            {"Consecutivo": 7, ACT_CIIU: "4711", ACT_VAL: 1000},
            {"Consecutivo": 7, ACT_CIIU: "7110", ACT_VAL: 500}])
        self.assertEqual(self.conceptos(det, "7"), {("OCC-0047", "C"): 1000})
        self.assertEqual(self.cuadre(enc, "7")["ciiu_pendientes"], [{"codigo": "7110", "valor": 500.0}])

    def test_saldo_a_favor_r34_compara_contra_negativo(self):
        enc, det = procesar(self.m, [declaracion(242, **{"20": 1000, "27": 1500})],
                            [{"Consecutivo": 242, ACT_CIIU: "6201", ACT_VAL: 1000}])
        c = self.cuadre(enc, "242")
        self.assertEqual(c["esperado"], -500)
        self.assertEqual(c["estado"], cc.CUADRADO)

    def test_pago_voluntario_reparte_por_clasificacion_y_cuadra(self):
        enc, det = procesar(self.m, [declaracion(1385, **{"20": 400000, "39": 197588})], [
            {"Consecutivo": 1385, ACT_CIIU: "4711", ACT_VAL: 300000},
            {"Consecutivo": 1385, ACT_CIIU: "6201", ACT_VAL: 100000}])
        self.assertEqual(sum(self.conceptos(det, "1385").values()), 597588)
        c = self.cuadre(enc, "1385")
        self.assertEqual(c["estado"], cc.CUADRADO)
        self.assertEqual(enc.set_index("consecutivo_cxc").loc["1385", "datos_extra"]["renglones"]["40"], 597588)

    def test_total_del_encabezado_sigue_siendo_r35(self):
        """H-C3 no está aprobado: el total visible no cambia; r40 queda guardado aparte."""
        enc, _ = procesar(self.m, [declaracion(9, **{"20": 1000, "37": 80, "39": 20})],
                          [{"Consecutivo": 9, ACT_CIIU: "4711", ACT_VAL: 1000}])
        fila = enc.set_index("consecutivo_cxc").loc["9"]
        self.assertEqual(fila["total_a_pagar"], 1000)
        self.assertEqual(fila["datos_extra"]["renglones"]["40"], 1100)

    def test_fuente_inconsistente_queda_pendiente_de_validacion(self):
        """r38 mayor que r35+r37 sin explicación: la regla vigente lo carga al ICA, pero el
        radicado no se da por cuadrado."""
        enc, det = procesar(self.m, [declaracion(2653, **{"20": 36000, "23": 1000, "38": 598000})],
                            [{"Consecutivo": 2653, ACT_CIIU: "6201", ACT_VAL: 36000}])
        self.assertEqual(sum(self.conceptos(det, "2653").values()), 598000)
        c = self.cuadre(enc, "2653")
        self.assertEqual(c["estado"], cc.PEND_VALIDACION)
        self.assertEqual(c["ajuste_r40"], 561000)
        self.assertTrue(any("r35−r36+r37" in m for m in c["motivos"]))

    def test_descuadre_positivo_y_negativo(self):
        self.assertEqual(cc.evaluar({"20": 100, "33": 100, "35": 100, "38": 100, "40": 100}, 150)["diferencia"], 50)
        e = cc.evaluar({"20": 100, "33": 100, "35": 100, "38": 100, "40": 100}, 60)
        self.assertEqual((e["estado"], e["diferencia"]), (cc.DESCUADRADO, -40))

    def test_sin_renglon_40_ni_34_pendiente_de_validacion(self):
        self.assertEqual(cc.evaluar({"20": 100}, 100)["estado"], cc.PEND_VALIDACION)

    def test_error_de_procesamiento(self):
        self.assertEqual(cc.error("boom")["estado"], cc.ERROR)

    def test_col_renglon_ancla_al_inicio(self):
        self.assertEqual(cc.col_renglon(["127. Otro", "27. Menos retenciones"], "27"), "27. Menos retenciones")


@override_settings(GOBS_PG_ENABLED=False)
class BloqueoEnvioTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.p = Proceso.objects.create(municipio=cls.m, codigo="DECLAREYPAGUE", nombre="Declare y pague")
        cls.u = CustomUser.objects.create_user("caldas", "c@x.co", "x", municipio=cls.m, rol="ADMIN")
        cls.otro_m = Municipio.objects.create(codigo="ESTRELLA", nombre="Estrella")
        cls.otro = CustomUser.objects.create_user("estrella", "e@x.co", "x", municipio=cls.otro_m)
        ej = Ejecucion.objects.create(proceso=cls.p, usuario=cls.u, estado="COMPLETADO")
        for consec, estado in [("1", cc.CUADRADO), ("2", cc.PEND_HOMOLOGACION), ("3", None)]:
            extra = {"cuadre": {"estado": estado, "motivos": ["x"]}} if estado else {}
            enc = EncabezadoCXC.objects.create(proceso=cls.p, ejecucion=ej, consecutivo_cxc=consec,
                                               estado_pago="✓ Pago realizado", datos_extra=extra)
            DetalleCXC.objects.create(encabezado=enc, codigo_concepto="OCC-0047", centro_costo="C",
                                      valor_unitario=10, valor_total=10)

    def test_bloqueados(self):
        self.assertEqual(cc.bloqueados(self.p), {"2"})            # "3" sin evaluar no se bloquea

    def test_export_saimyr_excluye_y_no_marca_enviado(self):
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/exportar/{self.p.id}/?tab=detalle&format=csv")
        self.assertEqual(r.status_code, 200)
        cuerpo = r.content.decode("utf-8-sig").splitlines()
        radicados = {l.split(",")[0] for l in cuerpo[1:]}
        self.assertEqual(radicados, {"1", "3"})
        self.assertEqual(r["X-Radicados-Excluidos"], "1")
        self.assertFalse(EnvioMunicipio.objects.filter(proceso=self.p, consecutivo_cxc="2").exists())
        self.assertTrue(EnvioMunicipio.objects.filter(proceso=self.p, consecutivo_cxc="1").exists())

    def test_envio_por_correo_usa_la_misma_exclusion(self):
        from etl.services import envio_exportaciones
        nombre, contenido, _ = envio_exportaciones._exportar(self.u, self.p, {"tab": "detalle", "format": "csv"})
        self.assertNotIn("\n2,", contenido.decode("utf-8-sig"))

    def test_control_de_cuadre_y_descarga(self):
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/cuadre/{self.p.id}/")
        self.assertContains(r, "Pendiente de homologación")
        r = self.client.get(f"/etl/cuadre/{self.p.id}/?format=excel")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r["Content-Type"])

    def test_control_de_cuadre_aislado_por_municipio(self):
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(f"/etl/cuadre/{self.p.id}/").status_code, 302)

    def test_aviso_en_tablero(self):
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/dashboard/{self.p.id}/")
        self.assertContains(r, "sin cuadrar")

    def test_menu_control_de_cuadre_solo_con_proceso_habilitado(self):
        url = f"/etl/cuadre/{self.p.id}/"
        self.client.force_login(self.u)
        r = self.client.get(url)
        self.assertContains(r, f'href="{url}"')
        self.assertContains(r, 'header-nav-tab active">\n      <i class="bi bi-clipboard-check"', html=False)
        admin_otro = CustomUser.objects.create_user("adm_estrella", "a@x.co", "x", municipio=self.otro_m, rol="ADMIN")
        self.client.force_login(admin_otro)
        self.assertNotContains(self.client.get("/"), "Control de cuadre")

    def test_habilitar_otro_municipio_es_solo_registrarlo(self):
        p2 = Proceso.objects.create(municipio=self.otro_m, codigo="DECLAREYPAGUE", nombre="DYP otro")
        self.assertFalse(cc.aplica(p2))
        with mock.patch.object(cc, "HABILITADOS", cc.HABILITADOS | {("ESTRELLA", "DECLAREYPAGUE")}):
            self.assertTrue(cc.aplica(p2))
            admin_otro = CustomUser.objects.create_user("adm_e2", "b@x.co", "x", municipio=self.otro_m, rol="ADMIN")
            self.assertEqual(list(cc.procesos_habilitados(admin_otro)), [p2])


class OrigenInconsistenciaTests(Base):
    """Origen de cada inconsistencia: solo con evidencia; nulo no es cero; nada se atribuye
    al contribuyente sin la declaración original."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.copa = Municipio.objects.create(codigo="COPACABANA", nombre="Copacabana")
        CIIUMunicipio.objects.create(municipio=cls.copa, codigo="7110", tipo="SERVICIOS")
        cls.p = Proceso.objects.create(municipio=cls.m, codigo="DECLAREYPAGUE", nombre="Declare y pague")
        cls.u = CustomUser.objects.create_user("caldas2", "c2@x.co", "x", municipio=cls.m, rol="ADMIN")
        cls.op = CustomUser.objects.create_user("oper2", "o2@x.co", "x", municipio=cls.m, rol="OPERADOR")
        cls.otro = CustomUser.objects.create_user("copa2", "p2@x.co", "x", municipio=cls.copa, rol="ADMIN")

    def diag(self, extra):
        from etl.services import origen_cuadre as oc
        return oc.diagnosticar(extra, oc.Catalogo(self.m))

    def test_estado_dato_distingue_nulo_vacio_cero_valor(self):
        self.assertEqual([cc.estado_dato(v) for v in (None, float("nan"), "", "  ", 0, "0", 7000, "7000", "abc")],
                         ["nulo", "nulo", "vacio", "vacio", "cero", "cero", "valor", "valor", "texto"])

    def test_motivos_con_punto_de_miles(self):
        c = cc.evaluar({"20": 7000, "40": 0, "33": 0, "35": 0, "38": 0}, 0, [{"codigo": "7110", "valor": 7000}])
        self.assertIn("impuesto 7.000 no enviado", " ".join(c["motivos"]))

    def test_traza_guarda_estado_de_cada_renglon_y_actividad(self):
        d = declaracion("1", **{"20": 7000})
        d[R["21"]] = None  # celda vacía en Excel / NULL en GOBS
        enc, _ = procesar(self.m, [d], [{"Consecutivo": 1, ACT_CIIU: "7110-Arquitectura", ACT_VAL: 7000}])
        extra = enc.iloc[0]["datos_extra"]
        self.assertEqual(extra["fuente_renglones"]["21"], "nulo")
        self.assertEqual(extra["fuente_renglones"]["23"], "cero")
        self.assertEqual(extra["fuente_renglones"]["20"], "valor")
        self.assertEqual(extra["actividades"][0]["codigo"], "7110")
        self.assertEqual(extra["actividades"][0]["estado_impuesto"], "valor")
        self.assertEqual(extra["actividades"][0]["clasificacion"], "")

    def test_ciiu_valido_en_otro_municipio_es_parametrizacion(self):
        enc, _ = procesar(self.m, [declaracion("1", **{"20": 7000})],
                          [{"Consecutivo": 1, ACT_CIIU: "7110-Arquitectura", ACT_VAL: 7000}])
        causas = self.diag(enc.iloc[0]["datos_extra"])
        self.assertEqual(causas[0]["origen"], "PARAM_CIIU")
        self.assertEqual(causas[0]["ciiu"], "7110")
        self.assertNotIn("contribuyente", causas[0]["causa"].lower())

    def test_ciiu_en_ningun_catalogo_queda_pendiente_de_confirmacion(self):
        enc, _ = procesar(self.m, [declaracion("1", **{"20": 10000})],
                          [{"Consecutivo": 1, ACT_CIIU: "0002-Otras actividades", ACT_VAL: 10000}])
        self.assertEqual(self.diag(enc.iloc[0]["datos_extra"])[0]["origen"], "PENDIENTE")

    def test_renglon_sin_codigo_es_homologacion(self):
        enc, _ = procesar(self.m, [declaracion("1", **{"20": 1000, "32": 300})],
                          [{"Consecutivo": 1, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000}])
        self.assertEqual({x["origen"] for x in self.diag(enc.iloc[0]["datos_extra"])}, {"HOMOLOGACION"})

    def test_total_que_descuenta_algo_sin_dato_no_culpa_al_contribuyente(self):
        d = declaracion("1", **{"20": 1000, "33": 700})
        d[R["32"]] = None
        enc, _ = procesar(self.m, [d], [{"Consecutivo": 1, ACT_CIIU: "4711-Comercio", ACT_VAL: 1000}])
        x = self.diag(enc.iloc[0]["datos_extra"])[0]
        self.assertEqual(x["origen"], "PENDIENTE")
        self.assertIn("32", " ".join(x["evidencia"]))

    def test_cuadrado_no_tiene_causas_y_antiguo_pide_reprocesar(self):
        self.assertEqual(self.diag({"cuadre": {"estado": cc.CUADRADO}}), [])
        self.assertEqual(self.diag({})[0]["origen"], "PENDIENTE")

    def _enc(self):
        enc, det = procesar(self.m, [declaracion("124", **{"20": 7000})],
                            [{"Consecutivo": 124, ACT_CIIU: "7110-Arquitectura", ACT_VAL: 7000}])
        ej = Ejecucion.objects.create(proceso=self.p, usuario=self.u, estado="COMPLETADO")
        return EncabezadoCXC.objects.create(proceso=self.p, ejecucion=ej, consecutivo_cxc="124",
                                            datos_extra=enc.iloc[0]["datos_extra"])

    def test_lista_y_detalle_muestran_origen_accion_y_enlace_ciiu(self):
        self._enc()
        self.client.force_login(self.u)
        r = self.client.get(f"/etl/cuadre/{self.p.id}/")
        self.assertContains(r, "Origen de la inconsistencia")
        self.assertContains(r, "Parametrización CIIU")
        r = self.client.get(f"/etl/cuadre/{self.p.id}/124/")
        self.assertContains(r, "Llegó como")
        self.assertContains(r, "−$ 7.000")
        from django.urls import reverse
        self.assertContains(r, reverse("cargar_ciiu", args=["CALDAS"]) + "?q=7110")
        r = self.client.get(f"/etl/cuadre/{self.p.id}/?format=excel")
        self.assertEqual(r.status_code, 200)

    def test_detalle_respeta_permisos(self):
        self._enc()
        self.client.force_login(self.otro)
        self.assertEqual(self.client.get(f"/etl/cuadre/{self.p.id}/124/").status_code, 302)
        self.client.force_login(self.op)  # operador ve el detalle, pero no el botón de editar CIIU
        r = self.client.get(f"/etl/cuadre/{self.p.id}/124/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Abrir Codificación CIIU")
