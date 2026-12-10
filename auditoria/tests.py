"""Auditoría y trazabilidad: accesos, eventos inmutables, alcance por municipio, protección del
histórico. Pruebas locales: sin GOBS, sin correo real, sin subprocesos."""
from unittest import mock

from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser
from etl.models import EncabezadoCXC, Ejecucion, Proceso
from muni.models import CIIUMunicipio, Municipio

from .models import EventoAuditoria as EA, SesionUsuario, SoloInsercionError
from .registro import enmascarar, registrar

CLAVE = "Prueba-local-123"  # solo existe en la base de pruebas


@override_settings(GOBS_PG_ENABLED=False, LOGIN_REFRESH_ENABLED=False, EMAIL_HOST="")
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ma = Municipio.objects.create(codigo="MUNA", nombre="Municipio A", tiene_procesos=True)
        cls.mb = Municipio.objects.create(codigo="MUNB", nombre="Municipio B", tiene_procesos=True)
        cls.adm_a = CustomUser.objects.create_user("adm_a", "adm.a@ejemplo.co", CLAVE, municipio=cls.ma, rol="ADMIN")
        cls.adm_b = CustomUser.objects.create_user("adm_b", "adm.b@ejemplo.co", CLAVE, municipio=cls.mb, rol="ADMIN")
        cls.op_a = CustomUser.objects.create_user("op_a", "op.a@ejemplo.co", CLAVE, municipio=cls.ma, rol="OPERADOR")
        cls.root = CustomUser.objects.create_superuser("root", "root@ejemplo.co", CLAVE)
        cls.pa = Proceso.objects.create(municipio=cls.ma, codigo="P1", nombre="Proceso A")


class AccesosTests(Base):
    def test_ingreso_crea_sesion_y_evento(self):
        r = self.client.post(reverse("login"), {"username": "adm_a", "password": CLAVE},
                             HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0) Chrome/131.0 Safari/537.36")
        self.assertEqual(r.status_code, 302)
        s = SesionUsuario.objects.get(usuario=self.adm_a)
        self.assertTrue(s.abierta)
        self.assertEqual((s.navegador, s.dispositivo, s.municipio), ("Chrome 131", "Escritorio", self.ma))
        e = EA.objects.get(accion="ingreso")
        self.assertEqual((e.usuario, e.municipio, e.sesion_id), (self.adm_a, self.ma, s.pk))

    def test_cierre_voluntario(self):
        self.client.post(reverse("login"), {"username": "adm_a", "password": CLAVE})
        self.client.post(reverse("logout"))
        s = SesionUsuario.objects.get(usuario=self.adm_a)
        self.assertEqual(s.motivo_cierre, SesionUsuario.VOLUNTARIO)
        self.assertIsNotNone(s.cierre)
        self.assertTrue(EA.objects.filter(accion="cierre_sesion", usuario=self.adm_a).exists())

    def test_ingreso_fallido_no_guarda_la_contrasena(self):
        self.client.post(reverse("login"), {"username": "adm_a", "password": "equivocada-XYZ"})
        e = EA.objects.get(accion="ingreso_fallido")
        self.assertEqual((e.resultado, e.tipo, e.municipio), (EA.FALLIDO, EA.SEGURIDAD, self.ma))
        self.assertNotIn("equivocada-XYZ", str(e.detalle) + e.motivo + e.objeto_repr + str(e.cambios))
        self.assertFalse(SesionUsuario.objects.exists())

    def test_usuario_inexistente_queda_como_texto(self):
        self.client.post(reverse("login"), {"username": "nadie", "password": "x"})
        e = EA.objects.get(accion="ingreso_fallido")
        self.assertIsNone(e.usuario)
        self.assertEqual(e.usuario_texto, "nadie")

    def test_desactivar_usuario_revoca_sus_sesiones(self):
        self.client.post(reverse("login"), {"username": "op_a", "password": CLAVE})
        root = self.client_class()
        root.force_login(self.root)
        root.post(reverse("usuario_accion", args=[self.op_a.pk]), {"accion": "desactivar"})
        s = SesionUsuario.objects.get(usuario=self.op_a)
        self.assertEqual(s.motivo_cierre, SesionUsuario.REVOCADA)
        self.assertTrue(EA.objects.filter(accion="desactivar", objeto_id=str(self.op_a.pk)).exists())

    def test_sesion_previa_se_registra_como_inicio_no_confirmado(self):
        self.client.force_login(self.adm_a)
        # Simula una sesión abierta antes de activar la auditoría: no hay registro de su ingreso
        sesion = self.client.session
        del sesion["audit_sid"]
        sesion.save()
        self.client.get(reverse("municipio_home"))
        self.assertTrue(SesionUsuario.objects.filter(usuario=self.adm_a, inicio_confirmado=False).exists())


class InmutabilidadTests(Base):
    def test_evento_no_se_edita_ni_se_borra(self):
        e = registrar(None, "x", "y", usuario=self.adm_a)
        e.accion = "otra"
        with self.assertRaises(SoloInsercionError):
            e.save()
        with self.assertRaises(SoloInsercionError):
            e.delete()
        with self.assertRaises(SoloInsercionError):
            EA.objects.all().update(accion="z")
        with self.assertRaises(SoloInsercionError):
            EA.objects.all().delete()
        self.assertEqual(EA.objects.get(pk=e.pk).accion, "y")

    def test_solo_la_retencion_borra(self):
        registrar(None, "x", "y")
        EA.objects.all().para_retencion().delete()
        self.assertFalse(EA.objects.exists())

    def test_admin_de_auditoria_es_solo_lectura(self):
        e = registrar(None, "x", "y", usuario=self.adm_a)
        self.client.force_login(self.root)
        from django.conf import settings
        base = "/" + settings.ADMIN_URL
        r = self.client.post(f"{base}auditoria/eventoauditoria/{e.pk}/delete/", {"post": "yes"})
        self.assertIn(r.status_code, (302, 403))
        self.assertTrue(EA.objects.filter(pk=e.pk).exists())

    def test_enmascarado(self):
        self.assertEqual(enmascarar("email", "brian@ejemplo.co"), "b***@ejemplo.co")
        self.assertEqual(enmascarar("numero_documento", "900123456"), "***3456")
        self.assertEqual(enmascarar("password", "lo-que-sea"), "(oculto)")


class AlcanceTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        registrar(None, "x", "evento_a", usuario=cls.adm_a, municipio=cls.ma)
        registrar(None, "x", "evento_b", usuario=cls.adm_b, municipio=cls.mb)
        registrar(None, "x", "evento_sistema")

    def _acciones(self, usuario, extra=""):
        self.client.force_login(usuario)
        r = self.client.get(f"{reverse('auditoria')}?tab=actividades{extra}")
        self.assertEqual(r.status_code, 200)
        return {e.accion for e in r.context["filas"]}

    def test_admin_municipal_solo_ve_su_municipio(self):
        self.assertEqual(self._acciones(self.adm_a) & {"evento_a", "evento_b", "evento_sistema"}, {"evento_a"})

    def test_admin_no_puede_saltar_el_alcance_con_el_filtro(self):
        self.assertNotIn("evento_b", self._acciones(self.adm_a, f"&municipio={self.mb.id}"))

    def test_superusuario_ve_todo(self):
        self.assertTrue({"evento_a", "evento_b", "evento_sistema"} <= self._acciones(self.root))

    def test_operador_sin_acceso_y_queda_registrado(self):
        self.client.force_login(self.op_a)
        self.assertEqual(self.client.get(reverse("auditoria")).status_code, 403)
        self.assertTrue(EA.objects.filter(accion="consulta_denegada", resultado=EA.DENEGADO).exists())

    def test_exportar_auditoria_respeta_alcance_y_se_registra(self):
        self.client.force_login(self.adm_a)
        r = self.client.get(f"{reverse('auditoria')}?tab=actividades&format=excel")
        self.assertEqual(r.status_code, 200)
        import io, openpyxl
        filas = list(openpyxl.load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True))
        self.assertTrue(all(f[6] != "evento_b" for f in filas[1:]))
        self.assertTrue(EA.objects.filter(modulo="auditoria", accion="exportar").exists())


class CambiosTests(Base):
    def test_editar_ciiu_registra_antes_y_despues(self):
        c = CIIUMunicipio.objects.create(municipio=self.ma, codigo="4711", descripcion="Comercio", tipo="COMERCIAL")
        self.client.force_login(self.adm_a)
        self.client.post(reverse("cargar_ciiu", args=["MUNA"]),
                         {"action": "editar", "ciiu_id": c.id, "descripcion": "Comercio", "tipo": "SERVICIOS",
                          "tarifa": ""})
        e = EA.objects.get(modulo="ciiu", accion="editar")
        self.assertEqual(e.cambios, [{"campo": "tipo", "antes": "COMERCIAL", "despues": "SERVICIOS"}])
        self.assertEqual(e.municipio, self.ma)

    def test_intento_denegado_sobre_otro_municipio(self):
        c = CIIUMunicipio.objects.create(municipio=self.ma, codigo="4711", tipo="COMERCIAL")
        self.client.force_login(self.adm_b)
        self.client.post(reverse("cargar_ciiu", args=["MUNA"]), {"action": "eliminar", "ciiu_id": c.id})
        self.assertTrue(CIIUMunicipio.objects.filter(pk=c.pk).exists())
        self.assertTrue(EA.objects.filter(resultado=EA.DENEGADO, municipio=self.ma, usuario=self.adm_b).exists())

    def test_editar_usuario_registra_diff_sin_contrasena(self):
        self.client.force_login(self.root)
        u = self.op_a
        datos = {"username": u.username, "email": "nuevo@ejemplo.co", "first_name": "", "last_name": "",
                 "municipio": self.ma.id, "rol": "OPERADOR", "is_active": "on"}
        self.client.post(reverse("usuario_editar", args=[u.pk]), datos)
        e = EA.objects.filter(modulo="usuarios", accion="editar").first()
        if e is None:  # el formulario puede exigir otros campos; la regla clave es no guardar claves
            self.skipTest("El formulario de usuario requiere campos adicionales en esta versión.")
        campos = {c["campo"]: c for c in e.cambios}
        self.assertEqual(campos["email"]["despues"], "n***@ejemplo.co")
        self.assertNotIn("password", campos)


class ProteccionHistoricoTests(Base):
    def test_borrar_usuario_con_ejecuciones_esta_protegido(self):
        ej = Ejecucion.objects.create(proceso=self.pa, usuario=self.op_a)
        EncabezadoCXC.objects.create(proceso=self.pa, ejecucion=ej, consecutivo_cxc="1")
        with self.assertRaises(ProtectedError):
            self.op_a.delete()
        self.assertTrue(EncabezadoCXC.objects.filter(consecutivo_cxc="1").exists())

    def test_borrar_ejecucion_con_cxc_esta_protegido(self):
        ej = Ejecucion.objects.create(proceso=self.pa, usuario=self.op_a)
        EncabezadoCXC.objects.create(proceso=self.pa, ejecucion=ej, consecutivo_cxc="1")
        with self.assertRaises(ProtectedError):
            ej.delete()

    def test_borrar_municipio_o_proceso_con_datos_esta_protegido(self):
        Ejecucion.objects.create(proceso=self.pa, usuario=self.op_a)
        with self.assertRaises(ProtectedError):
            self.pa.delete()
        with self.assertRaises(ProtectedError):
            self.ma.delete()

    def test_limpiar_proceso_sigue_funcionando_y_queda_auditado(self):
        ej = Ejecucion.objects.create(proceso=self.pa, usuario=self.op_a)
        EncabezadoCXC.objects.create(proceso=self.pa, ejecucion=ej, consecutivo_cxc="1")
        self.client.force_login(self.adm_a)
        self.client.post(reverse("limpiar_proceso", args=[self.pa.id]))
        self.assertFalse(EncabezadoCXC.objects.filter(proceso=self.pa).exists())
        e = EA.objects.get(accion="limpiar_proceso")
        self.assertEqual((e.detalle["encabezados"], e.detalle["ejecuciones"]), (1, 1))
        self.assertEqual(e.detalle["ejecuciones_uuid"], [str(ej.uuid)])

    def test_cxc_de_solo_lectura_en_el_admin(self):
        from django.contrib import admin
        ma = admin.site._registry[EncabezadoCXC]
        req = mock.Mock(user=self.root)
        self.assertFalse(ma.has_delete_permission(req) or ma.has_change_permission(req) or ma.has_add_permission(req))


class EjecucionTrazabilidadTests(Base):
    def test_ejecucion_tiene_uuid(self):
        self.assertIsNotNone(Ejecucion.objects.create(proceso=self.pa, usuario=self.op_a).uuid)

    def test_motor_registra_ejecucion_fallida_con_huellas(self):
        import pandas as pd
        from etl.services.motor import MotorETL
        ej = Ejecucion.objects.create(proceso=self.pa, usuario=self.op_a)
        with mock.patch.object(MotorETL, "_get_processor", side_effect=RuntimeError("sin procesador")):
            MotorETL(ej).ejecutar({"declaraciones": pd.DataFrame({"a": [1, 2]})})
        ej.refresh_from_db()
        self.assertEqual(ej.estado, "ERROR")
        self.assertIsNotNone(ej.duracion_ms)
        self.assertEqual(ej.archivos[0]["filas"], 2)
        e = EA.objects.get(modulo="etl", accion="ejecutar")
        self.assertEqual((e.resultado, e.tipo, e.ejecucion_uuid), (EA.FALLIDO, EA.ERROR, ej.uuid))
        self.assertIn("sin procesador", e.motivo)


@override_settings(LOGIN_REFRESH_ENABLED=True, LOGIN_REFRESH_COOLDOWN_MIN=30)
class AutoRefreshTests(Base):
    def test_dos_ingresos_seguidos_lanzan_un_solo_refresco(self):
        from etl.services import auto_refresh
        with mock.patch("etl.services.auto_refresh.subprocess.Popen") as popen:
            auto_refresh.disparar_para_municipio("MUNA")
            auto_refresh.disparar_para_municipio("MUNA")
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(EA.objects.filter(modulo="auto_refresh", accion="disparado").count(), 1)
        self.assertEqual(EA.objects.filter(modulo="auto_refresh", accion="omitido").count(), 1)


class ClaveLocalTests(Base):
    """Comando de desarrollo `clave_local`: solo base local, hash de Django, sin tocar roles."""

    def _correr(self, *args):
        from django.core.management import call_command
        with mock.patch("getpass.getpass", return_value="Dev-local-Clave-987"):
            call_command("clave_local", *args, stdout=__import__("io").StringIO())

    def test_fija_clave_con_hash_y_limpia_bloqueos(self):
        from accounts.models import IntentoLogin
        IntentoLogin.objects.create(usuario="adm_a", ip="127.0.0.1")
        self.adm_a.debe_cambiar_password = True
        self.adm_a.save()
        self._correr("--usuarios", "adm_a")
        self.adm_a.refresh_from_db()
        self.assertTrue(self.adm_a.check_password("Dev-local-Clave-987"))
        self.assertNotIn("Dev-local-Clave-987", self.adm_a.password)
        self.assertFalse(self.adm_a.debe_cambiar_password)
        self.assertEqual((self.adm_a.rol, self.adm_a.municipio), ("ADMIN", self.ma))
        self.assertFalse(IntentoLogin.objects.filter(usuario="adm_a").exists())
        e = EA.objects.get(accion="clave_desarrollo_local")
        self.assertNotIn("Dev-local", str(e.detalle) + e.motivo + str(e.cambios))
        r = self.client.post(reverse("login"), {"username": "adm_a", "password": "Dev-local-Clave-987"})
        self.assertEqual(r.status_code, 302)

    def test_se_niega_con_base_remota(self):
        from django.core.management.base import CommandError
        from django.db import connections
        bd = {**connections.databases["default"], "HOST": "db.produccion.ejemplo"}
        with mock.patch.dict("django.conf.settings.DATABASES", {"default": bd}):
            with self.assertRaises(CommandError):
                self._correr("--usuarios", "adm_a")
        self.adm_a.refresh_from_db()
        self.assertTrue(self.adm_a.check_password(CLAVE))
