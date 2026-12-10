"""Superadministrador GOBS, selector de municipio, roles, matriz de permisos y antiescalamiento."""
from django.contrib.sessions.models import Session
from django.test import TestCase
from django.urls import reverse

from accounts import catalogo, permisos, roles
from accounts.models import CustomUser, Rol
from auditoria.models import EventoAuditoria as EA, SoloInsercionError
from etl.models import Proceso
from muni.models import Municipio


def _u(nombre, mun=None, rol="OPERADOR", **kw):
    return CustomUser.objects.create_user(nombre, f"{nombre}@x.co", "Clave-Segura-2026", municipio=mun, rol=rol, **kw)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cal = Municipio.objects.create(codigo="CALDAS", nombre="Caldas", tiene_procesos=True, orden=1)
        cls.env = Municipio.objects.create(codigo="ENVIGADO", nombre="Envigado", tiene_procesos=True, orden=2)
        cls.sab = Municipio.objects.create(codigo="SABANETA", nombre="Sabaneta", orden=3)
        cls.p_cal = Proceso.objects.create(municipio=cls.cal, codigo="DECLAREYPAGUE", nombre="Declare y pague")
        cls.sa = _u("superadminGOBS", rol="SUPERADMIN")
        cls.adm_cal = _u("adminCaldas", cls.cal, "ADMIN")
        cls.adm_env = _u("adminEnvigado", cls.env, "ADMIN")
        cls.op_multi = _u("opMulti", cls.cal, "OPERADOR")
        cls.op_multi.municipios_adicionales.add(cls.env)
        cls.auditor = _u("auditorCal", cls.cal, "AUDITOR")


class RolesYGruposTests(Base):
    def test_roles_del_sistema_y_grupo_sincronizado(self):
        self.assertEqual(set(Rol.objects.values_list("codigo", flat=True)), set(catalogo.ROLES_SISTEMA))
        self.assertEqual(roles.permisos_de(self.sa), catalogo.CODENAMES)
        self.assertTrue(self.adm_cal.has_perm("accounts.ciiu__editar"))
        self.assertFalse(self.adm_cal.has_perm("accounts.homologaciones__aprobar"))
        self.adm_cal.rol = "CONSULTA"
        self.adm_cal.save()
        u = CustomUser.objects.get(pk=self.adm_cal.pk)
        self.assertEqual([g.rol_cuadra.codigo for g in u.groups.all()], ["CONSULTA"])
        self.assertFalse(u.has_perm("accounts.ciiu__editar"))

    def test_superadmin_funcional_no_es_superusuario_tecnico(self):
        self.assertTrue(permisos.es_superadmin(self.sa))
        self.assertFalse(self.sa.is_superuser or self.sa.is_staff)
        self.assertIsNone(permisos.municipios_ids(self.sa))

    def test_ningun_rol_municipal_tiene_permisos_globales(self):
        for c, d in catalogo.ROLES_SISTEMA.items():
            if d["alcance"] == "MUNICIPAL":
                self.assertFalse(d["permisos"] & catalogo.SOLO_GLOBAL, c)


class AccesoTransversalTests(Base):
    def test_superadmin_entra_a_todo(self):
        self.client.force_login(self.sa)
        for url in (reverse("admin_centro"), reverse("admin_municipios"), reverse("admin_roles"),
                    reverse("admin_homologaciones"), reverse("usuarios"), reverse("auditoria"),
                    reverse("cuadre", args=[self.p_cal.id])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        # sin municipio elegido, Inicio lleva al centro de administración
        self.assertRedirects(self.client.get(reverse("municipio_home")), reverse("admin_centro"))

    def test_admin_municipal_aislado(self):
        self.client.force_login(self.adm_env)
        self.assertEqual(self.client.get(reverse("admin_centro")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin_roles")).status_code, 403)
        r = self.client.get(reverse("cuadre", args=[self.p_cal.id]))
        self.assertNotEqual(r.status_code, 200)
        self.assertTrue(EA.objects.filter(accion="permiso_denegado", resultado=EA.DENEGADO).exists())

    def test_auditor_solo_consulta(self):
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(reverse("auditoria")).status_code, 200)
        self.assertEqual(self.client.get(reverse("ejecutar_proceso", args=[self.p_cal.id])).status_code, 200)
        self.assertEqual(self.client.post(reverse("ejecutar_proceso", args=[self.p_cal.id])).status_code, 403)


class SelectorMunicipioTests(Base):
    def cambiar(self, valor):
        return self.client.post(reverse("cambiar_municipio"), {"municipio": valor})

    def test_superadmin_cambia_sin_cerrar_sesion_y_no_persiste(self):
        self.client.force_login(self.sa)
        self.cambiar(self.cal.pk)
        r = self.client.get(reverse("municipio_home"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["municipio_actual"], self.cal)
        self.assertContains(r, "Todos los municipios")            # selector en el encabezado
        self.cambiar("todos")
        self.assertRedirects(self.client.get(reverse("municipio_home")), reverse("admin_centro"))
        self.assertIsNone(CustomUser.objects.get(pk=self.sa.pk).municipio_id)
        self.assertTrue(EA.objects.filter(accion="cambiar_municipio").exists())

    def test_municipio_nuevo_aparece_sin_cambiar_codigo(self):
        nuevo = Municipio.objects.create(codigo="ITAGUI", nombre="Itagüí", orden=9)
        self.client.force_login(self.sa)
        self.assertContains(self.client.get(reverse("admin_centro")), "Itagüí")
        self.cambiar(nuevo.pk)
        self.assertEqual(self.client.get(reverse("municipio_home")).context["municipio_actual"], nuevo)

    def test_usuario_multimunicipio_solo_sus_municipios(self):
        self.client.force_login(self.op_multi)
        self.cambiar(self.env.pk)
        r = self.client.get(reverse("municipio_home"))
        self.assertEqual(r.context["municipio_actual"], self.env)
        self.assertEqual(self.cambiar(self.sab.pk).status_code, 403)          # manipulación del POST
        self.assertEqual(self.cambiar("todos").status_code, 403)
        self.op_multi.refresh_from_db()
        self.assertEqual(self.op_multi.municipio_id, self.cal.pk)              # el real no cambia
        self.assertTrue(permisos.del_municipio(self.op_multi, self.env))
        self.assertFalse(permisos.del_municipio(self.op_multi, self.sab))

    def test_admin_un_municipio_no_tiene_selector_ni_puede_forzarlo(self):
        self.client.force_login(self.adm_cal)
        self.assertNotIn("selector_municipios", self.client.get(reverse("municipio_home")).context)
        self.assertEqual(self.cambiar(self.env.pk).status_code, 403)
        s = self.client.session
        s["municipio_activo"] = self.env.pk                                   # sesión manipulada
        s.save()
        self.assertEqual(self.client.get(reverse("municipio_home")).context["municipio_actual"], self.cal)


class UsuariosTests(Base):
    def form(self, **kw):
        d = {"username": "nuevo", "email": "nuevo@x.co", "first_name": "", "last_name": "", "municipio": self.cal.pk,
             "rol": "OPERADOR", "is_active": "on", "modo_clave": "manual", "password": "Clave-Segura-2026",
             "forzar_cambio": "on"}
        d.update(kw)
        return d

    def test_crear_desactivar_y_revocar_sesiones(self):
        self.client.force_login(self.sa)
        r = self.client.post(reverse("usuario_nuevo"), self.form(municipios_adicionales=[self.env.pk]))
        self.assertEqual(r.status_code, 302)
        u = CustomUser.objects.get(username="nuevo")
        self.assertEqual(set(u.municipios_adicionales.all()), {self.env})
        self.assertTrue(u.has_perm("accounts.etl__ejecutar"))
        otro = self.client_class()
        otro.force_login(u)
        self.assertEqual(Session.objects.count(), 2)
        self.client.post(reverse("usuario_accion", args=[u.pk]), {"accion": "revocar_sesiones"})
        self.assertEqual(Session.objects.count(), 1)                          # solo queda la del superadmin
        self.assertNotEqual(otro.get(reverse("municipio_home")).status_code, 200)
        self.client.post(reverse("usuario_accion", args=[u.pk]), {"accion": "desactivar"})
        self.assertFalse(CustomUser.objects.get(pk=u.pk).is_active)
        self.assertTrue(EA.objects.filter(modulo="usuarios", accion="desactivar", objeto_id=str(u.pk)).exists())
        crea = EA.objects.get(modulo="usuarios", accion="crear", objeto_id=str(u.pk))
        self.assertNotIn("Clave-Segura-2026", str(crea.cambios) + str(crea.detalle) + crea.motivo)

    def test_sin_permiso_no_gestiona_usuarios(self):
        self.client.force_login(self.adm_cal)
        self.assertEqual(self.client.get(reverse("usuarios")).status_code, 403)
        self.assertEqual(self.client.post(reverse("usuario_nuevo"), self.form()).status_code, 403)

    def test_rol_municipal_de_gestion_no_escala(self):
        # Rol personalizado: gestiona usuarios de su municipio con permisos de operador
        rol = roles.crear_rol("GESTOR", "Gestor de usuarios")
        roles.fijar_permisos(rol, catalogo.ROLES_SISTEMA["OPERADOR"]["permisos"] | {
            "usuarios__consultar", "usuarios__crear", "usuarios__editar"})
        gestor = _u("gestor", self.cal, "GESTOR")
        self.client.force_login(gestor)
        lista = self.client.get(reverse("usuarios") + f"?municipio={self.env.pk}")   # filtro manipulado
        self.assertNotIn(self.adm_env, lista.context["usuarios"])
        self.assertNotIn(self.sa, lista.context["usuarios"])
        # no puede asignar ADMIN (tiene permisos que él no tiene) ni crear en otro municipio
        r = self.client.post(reverse("usuario_nuevo"), self.form(rol="ADMIN"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(CustomUser.objects.filter(username="nuevo").exists())
        r = self.client.post(reverse("usuario_nuevo"), self.form(municipio=self.env.pk))
        self.assertFalse(CustomUser.objects.filter(username="nuevo").exists())
        # no puede tocar al administrador ni al superadmin (URL manipulada)
        self.assertEqual(self.client.get(reverse("usuario_editar", args=[self.adm_cal.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("usuario_accion", args=[self.sa.pk]), {"accion": "temporal"}).status_code, 403)
        self.assertTrue(EA.objects.filter(accion="gestion_denegada").exists())

    def test_ultimo_superadmin_protegido(self):
        tecnico = _u("tecnico", is_superuser=True)
        self.client.force_login(tecnico)
        self.client.post(reverse("usuario_accion", args=[self.sa.pk]), {"accion": "desactivar"})
        self.assertTrue(CustomUser.objects.get(pk=self.sa.pk).is_active)
        r = self.client.post(reverse("usuario_editar", args=[self.sa.pk]),
                             {"username": "superadminGOBS", "email": self.sa.email, "rol": "ADMIN",
                              "municipio": self.cal.pk, "is_active": "on"})
        self.assertContains(r, "última cuenta activa")
        self.assertEqual(CustomUser.objects.get(pk=self.sa.pk).rol, "SUPERADMIN")


class MatrizPermisosTests(Base):
    def test_crear_rol_personalizado_con_matriz(self):
        self.client.force_login(self.sa)
        r = self.client.post(reverse("admin_rol_nuevo"), {"codigo": "ANALISTA_SR", "nombre": "Analista sénior",
                                                          "alcance": "MUNICIPAL", "activo": "on",
                                                          "p": ["cuadre__consultar", "cuadre__simular"]})
        rol = Rol.objects.get(codigo="ANALISTA_SR")
        self.assertRedirects(r, reverse("admin_rol", args=[rol.pk]))
        self.assertEqual(rol.codenames(), {"cuadre__consultar", "cuadre__simular"})
        ev = EA.objects.get(modulo="roles", accion="crear")
        self.assertIn("cuadre__simular", str(ev.cambios))

    def test_rol_municipal_no_recibe_permisos_globales_ni_fuera_de_catalogo(self):
        self.client.force_login(self.sa)
        rol = Rol.objects.get(codigo="ADMIN")
        r = self.client.post(reverse("admin_rol", args=[rol.pk]), {
            "nombre": rol.nombre, "alcance": "MUNICIPAL", "activo": "on",
            "p": ["homologaciones__aprobar", "inventado__todo"]})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("homologaciones__aprobar", rol.codenames())

    def test_rol_protegido_y_actor_sin_permiso(self):
        self.client.force_login(self.sa)
        sup = Rol.objects.get(codigo="SUPERADMIN")
        self.assertEqual(self.client.post(reverse("admin_rol", args=[sup.pk]),
                                          {"nombre": "x", "alcance": "GLOBAL", "p": []}).status_code, 403)
        self.assertEqual(roles.permisos_de(self.sa), catalogo.CODENAMES)
        self.client.force_login(self.adm_cal)
        self.assertEqual(self.client.post(reverse("admin_rol_nuevo"), {"codigo": "X_Y", "nombre": "x",
                                                                       "alcance": "GLOBAL"}).status_code, 403)
        self.assertEqual(roles.validar_permisos(self.adm_cal, Rol(alcance="MUNICIPAL"), {"auditoria__exportar"}), [])
        self.assertTrue(roles.validar_permisos(self.adm_cal, Rol(alcance="MUNICIPAL"), {"usuarios__crear"}))


class HistoricoProtegidoTests(Base):
    def test_auditoria_no_se_borra_ni_se_edita(self):
        ev = EA.objects.create(tipo=EA.CAMBIO, modulo="x", accion="y")
        with self.assertRaises(SoloInsercionError):
            ev.delete()
        with self.assertRaises(SoloInsercionError):
            EA.objects.all().delete()
