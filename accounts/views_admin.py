"""
Centro de administración de CuadraICA (Superadministrador GOBS y roles autorizados).

Reutiliza lo existente: usuarios (accounts.views), Codificación CIIU y Conceptos (muni),
Control de cuadre y Soluciones sugeridas (etl.views_cuadre), Auditoría (auditoria.views).
Cada vista valida el permiso del catálogo en el backend (accounts.middleware.PermisoModuloMiddleware
y las comprobaciones explícitas de cada POST).
"""
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from auditoria.models import EventoAuditoria as EA
from auditoria.registro import diff, registrar
from muni.models import Municipio

from . import catalogo, permisos, roles
from .middleware import SESION_MUNICIPIO, TODOS, municipios_seleccionables
from .models import CustomUser, Rol


def _exigir(request, modulo, accion, municipio=None):
    if not permisos.puede(request.user, modulo, accion, municipio):
        registrar(request, modulo, f"{accion}_denegado", tipo=EA.SEGURIDAD, resultado=EA.DENEGADO,
                  objeto_repr=request.path[:200], municipio=municipio)
        raise PermissionDenied("Su rol no tiene este permiso.")


# ── Selector global de municipio ─────────────────────────────────────────────

_VOLVER_SEGURO = ("/administracion/", "/auditoria/", "/etl/reporteria/", "/usuarios/")


@method_decorator(login_required, name="dispatch")
class CambiarMunicipioView(View):
    def post(self, request):
        valor = request.POST.get("municipio", "")
        u = request.user
        if valor == TODOS and permisos.es_superadmin(u):
            request.session[SESION_MUNICIPIO] = TODOS
            nombre = "Todos los municipios"
            destino_mun = None
        else:
            m = municipios_seleccionables(u).filter(pk=valor).first() if valor.isdigit() else None
            if m is None:
                registrar(request, "accesos", "cambiar_municipio", tipo=EA.SEGURIDAD, resultado=EA.DENEGADO,
                          detalle={"solicitado": valor[:20]})
                raise PermissionDenied("Municipio no autorizado.")
            request.session[SESION_MUNICIPIO] = m.pk
            nombre, destino_mun = m.nombre, m
        registrar(request, "accesos", "cambiar_municipio", tipo=EA.ACCESO, municipio=destino_mun,
                  detalle={"municipio": nombre})
        volver = request.POST.get("next", "")
        if (volver.startswith(_VOLVER_SEGURO)
                and url_has_allowed_host_and_scheme(volver, {request.get_host()}, require_https=request.is_secure())):
            return redirect(volver)
        return redirect("admin_centro" if destino_mun is None else "municipio_home")


# ── Centro ───────────────────────────────────────────────────────────────────

@method_decorator(login_required, name="dispatch")
class CentroView(View):
    def get(self, request):
        from etl.models import EncabezadoCXC, Ejecucion, Homologacion, Proceso
        from etl.services import cuadre_caldas as cc
        from auditoria.models import SesionUsuario
        u = request.user
        municipios = list(municipios_seleccionables(u))
        hace30 = timezone.now() - timedelta(days=30)
        ids = [m.pk for m in municipios]
        usuarios = dict(CustomUser.objects.filter(is_active=True, municipio_id__in=ids)
                        .values("municipio").annotate(n=Count("id")).values_list("municipio", "n"))
        procesos = dict(Proceso.objects.filter(activo=True, municipio_id__in=ids)
                        .values("municipio").annotate(n=Count("id")).values_list("municipio", "n"))
        errores = dict(Ejecucion.objects.filter(fecha_inicio__gte=hace30, proceso__municipio_id__in=ids)
                       .filter(Q(estado="ERROR") | Q(incidencias__isnull=False)).values("proceso__municipio")
                       .annotate(n=Count("id", distinct=True)).values_list("proceso__municipio", "n"))
        homol = dict(Homologacion.objects.filter(estado__in=Homologacion.ABIERTAS, municipio_id__in=ids)
                     .values("municipio").annotate(n=Count("id")).values_list("municipio", "n"))
        habilitados = {mun for mun, _ in cc.HABILITADOS}
        por_resolver = dict(EncabezadoCXC.objects.filter(proceso__municipio_id__in=ids,
                                                         proceso__municipio__codigo__in=habilitados,
                                                         datos_extra__cuadre__estado__in=list(cc.POR_RESOLVER))
                            .values("proceso__municipio").annotate(n=Count("id")).values_list("proceso__municipio", "n"))
        filas = []
        for m in municipios:
            ultima = (Ejecucion.objects.filter(proceso__municipio=m).select_related("proceso")
                      .order_by("-fecha_inicio").first())
            cuadre = cc.procesos_habilitados(u).filter(municipio=m).first()
            filas.append({"m": m, "usuarios": usuarios.get(m.pk, 0), "procesos": procesos.get(m.pk, 0),
                          "errores": errores.get(m.pk, 0), "homologaciones": homol.get(m.pk, 0),
                          "por_resolver": por_resolver.get(m.pk), "ultima": ultima, "cuadre": cuadre})
        kpis = {
            "municipios": len(municipios),
            "usuarios": CustomUser.objects.filter(is_active=True).filter(
                Q(municipio_id__in=ids) | Q(rol="SUPERADMIN")).count() if permisos.es_superadmin(u) else sum(usuarios.values()),
            "sesiones": SesionUsuario.objects.filter(motivo_cierre="", ultima_actividad__gte=timezone.now() - timedelta(hours=1)).count()
            if permisos.es_superadmin(u) else None,
            "homologaciones": sum(homol.values()),
            "errores": sum(errores.values()),
            "por_resolver": sum(v for v in por_resolver.values() if v),
            "denegados": EA.objects.filter(resultado=EA.DENEGADO, fecha__gte=timezone.now() - timedelta(days=7)).count()
            if permisos.es_superadmin(u) else None,
        }
        recientes = (EA.objects.filter(tipo__in=[EA.CAMBIO, EA.SEGURIDAD]).select_related("usuario", "municipio")
                     .order_by("-fecha")[:8]) if permisos.es_superadmin(u) else []
        return render(request, "administracion/centro.html", {
            "filas": filas, "kpis": kpis, "recientes": recientes,
            "p": roles.permisos_de(u), "es_super": permisos.es_superadmin(u),
        })


# ── Municipios ───────────────────────────────────────────────────────────────

class MunicipioForm(forms.ModelForm):
    class Meta:
        model = Municipio
        fields = ["codigo", "nombre", "prefijo_cxc", "color_primario", "color_secundario", "color_texto_header",
                  "orden", "tiene_procesos", "activo"]
        labels = {"codigo": "Código", "nombre": "Nombre", "prefijo_cxc": "Prefijo CXC",
                  "color_primario": "Color primario", "color_secundario": "Color secundario",
                  "color_texto_header": "Color del texto del encabezado", "orden": "Orden",
                  "tiene_procesos": "Tiene procesos en CuadraICA", "activo": "Activo"}
        widgets = {"color_primario": forms.TextInput(attrs={"type": "color"}),
                   "color_secundario": forms.TextInput(attrs={"type": "color"}),
                   "color_texto_header": forms.TextInput(attrs={"type": "color"})}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        for n, f in self.fields.items():
            if isinstance(f.widget, forms.CheckboxInput):
                f.widget.attrs["class"] = "form-check-input"
            elif f.widget.attrs.get("type") == "color":
                f.widget.attrs["class"] = "form-control form-control-color"
            else:
                f.widget.attrs["class"] = "form-control"
        if self.instance.pk:
            self.fields["codigo"].disabled = True   # lo usan rutas, procesos y archivos: no se renombra

    def clean_codigo(self):
        return (self.cleaned_data["codigo"] or "").strip().upper()


_CAMPOS_MUN = MunicipioForm.Meta.fields


@method_decorator(login_required, name="dispatch")
class MunicipiosView(View):
    def get(self, request):
        from etl.models import Proceso
        qs = Municipio.objects.annotate(
            n_usuarios=Count("usuarios", filter=Q(usuarios__is_active=True), distinct=True),
            n_ciiu=Count("ciiu", distinct=True), n_conceptos=Count("conceptos", distinct=True)).order_by("orden", "nombre")
        procesos = {}
        for p in Proceso.objects.filter(activo=True).order_by("orden"):
            procesos.setdefault(p.municipio_id, []).append(p)
        filas = [{"m": m, "procesos": procesos.get(m.pk, [])} for m in qs]
        return render(request, "administracion/municipios.html", {"filas": filas, "p": roles.permisos_de(request.user)})


@method_decorator(login_required, name="dispatch")
class MunicipioFormView(View):
    def _obj(self, pk):
        return get_object_or_404(Municipio, pk=pk) if pk else None

    def get(self, request, pk=None):
        m = self._obj(pk)
        return render(request, "administracion/municipio_form.html", {"form": MunicipioForm(instance=m), "m": m})

    def post(self, request, pk=None):
        m = self._obj(pk)
        _exigir(request, "municipios", "editar" if m else "crear")
        antes = {c: getattr(m, c) for c in _CAMPOS_MUN} if m else {}
        form = MunicipioForm(request.POST, instance=m)
        if not form.is_valid():
            return render(request, "administracion/municipio_form.html", {"form": form, "m": m})
        if m and m.activo and not form.cleaned_data["activo"]:
            _exigir(request, "municipios", "desactivar")
        obj = form.save()
        cambios = diff(antes, {c: getattr(obj, c) for c in _CAMPOS_MUN})
        registrar(request, "municipios", "editar" if m else "crear", tipo=EA.CAMBIO, objeto=obj,
                  objeto_repr=obj.nombre, municipio=obj, cambios=cambios)
        messages.success(request, f"Municipio {obj.nombre} {'actualizado' if m else 'creado'}. "
                                  "El escudo y los logos se cargan en Admin del municipio.")
        return redirect("admin_municipios")


# ── Roles y matriz de permisos ───────────────────────────────────────────────

def _matriz(seleccion, editable_por=None):
    """Filas por módulo con celdas por acción: None si no aplica; dict con estado si aplica."""
    filas = []
    for m, (nombre, acciones) in catalogo.MODULOS.items():
        celdas = []
        for a in catalogo.ACCIONES:
            if a not in acciones:
                celdas.append(None)
                continue
            c = catalogo.codename(m, a)
            celdas.append({"codename": c, "accion": catalogo.ACCIONES[a], "activo": c in seleccion,
                           "global": c in catalogo.SOLO_GLOBAL,
                           "bloqueado": editable_por is not None and c not in editable_por})
        filas.append({"modulo": m, "nombre": nombre, "celdas": celdas})
    return filas


@method_decorator(login_required, name="dispatch")
class RolesView(View):
    def get(self, request):
        lista = Rol.objects.select_related("grupo").annotate(
            n_permisos=Count("grupo__permissions", distinct=True)).order_by("-sistema", "nombre")
        usuarios = dict(CustomUser.objects.filter(is_active=True).values("rol").annotate(n=Count("id")).values_list("rol", "n"))
        for r in lista:
            r.n_usuarios = usuarios.get(r.codigo, 0)
        # Matriz comparativa: todos los roles lado a lado
        sel = {r.codigo: r.codenames() for r in lista}
        comparativa = []
        for m, (nombre, acciones) in catalogo.MODULOS.items():
            for a in acciones:
                c = catalogo.codename(m, a)
                comparativa.append({"modulo": nombre, "accion": catalogo.ACCIONES[a], "nuevo": a == acciones[0],
                                    "roles": [c in sel[r.codigo] for r in lista]})
        return render(request, "administracion/roles.html", {"roles": lista, "comparativa": comparativa,
                                                             "p": roles.permisos_de(request.user)})


class RolForm(forms.Form):
    codigo = forms.RegexField(regex=r"^[A-Z][A-Z0-9_]{2,19}$", label="Código", required=False,
                              error_messages={"invalid": "Mayúsculas, números o _ (3 a 20 caracteres)."})
    nombre = forms.CharField(max_length=80, label="Nombre")
    descripcion = forms.CharField(max_length=300, required=False, label="Descripción",
                                  widget=forms.Textarea(attrs={"rows": 2}))
    alcance = forms.ChoiceField(choices=Rol.ALCANCES, label="Alcance")
    activo = forms.BooleanField(required=False, initial=True, label="Activo")


@method_decorator(login_required, name="dispatch")
class RolView(View):
    template = "administracion/rol.html"

    def _ctx(self, request, rol, form, seleccion):
        actor = roles.permisos_de(request.user)
        editable = not (rol and rol.protegido) and permisos.puede(request.user, "roles", "editar" if rol else "crear")
        usuarios = CustomUser.objects.filter(rol=rol.codigo).select_related("municipio").order_by("username")[:50] if rol else []
        historial = EA.objects.filter(modulo="roles", objeto_repr=rol.codigo).select_related("usuario")[:20] if rol else []
        return {"rol": rol, "form": form, "matriz": _matriz(seleccion, actor), "editable": editable,
                "acciones": catalogo.ACCIONES, "usuarios": usuarios, "historial": historial,
                "plantillas": Rol.objects.filter(activo=True).order_by("nombre") if not rol else []}

    def get(self, request, pk=None):
        rol = get_object_or_404(Rol, pk=pk) if pk else None
        base = Rol.objects.filter(pk=request.GET.get("base")).first() if not rol and str(request.GET.get("base", "")).isdigit() else None
        inicial = {"alcance": Rol.MUNICIPAL, "activo": True}
        if rol:
            inicial = {"codigo": rol.codigo, "nombre": rol.nombre, "descripcion": rol.descripcion,
                       "alcance": rol.alcance, "activo": rol.activo}
        seleccion = rol.codenames() if rol else (base.codenames() & roles.permisos_de(request.user) if base else set())
        return render(request, self.template, self._ctx(request, rol, RolForm(initial=inicial), seleccion))

    def post(self, request, pk=None):
        rol = get_object_or_404(Rol, pk=pk) if pk else None
        _exigir(request, "roles", "editar" if rol else "crear")
        form = RolForm(request.POST)
        elegidos = set(request.POST.getlist("p"))
        if not form.is_valid():
            return render(request, self.template, self._ctx(request, rol, form, elegidos))
        d = form.cleaned_data
        if rol and rol.protegido:
            raise PermissionDenied("Rol protegido.")
        if d["alcance"] == Rol.GLOBAL and not permisos.es_superadmin(request.user):
            form.add_error("alcance", "Solo el Superadministrador crea roles de alcance global.")
        if rol is None:
            if not d.get("codigo"):
                form.add_error("codigo", "Indique el código del rol.")
            elif Rol.objects.filter(codigo=d["codigo"]).exists():
                form.add_error("codigo", "Ya existe un rol con ese código.")
        if Rol.objects.filter(nombre__iexact=d["nombre"]).exclude(pk=getattr(rol, "pk", None)).exists():
            form.add_error("nombre", "Ya existe un rol con ese nombre.")
        if rol and rol.activo and not d["activo"] and CustomUser.objects.filter(rol=rol.codigo, is_active=True).exists():
            form.add_error("activo", "Hay usuarios activos con este rol: reasígnelos antes de desactivarlo.")
        if rol and rol.sistema and d["alcance"] != rol.alcance:
            form.add_error("alcance", "El alcance de un rol del sistema no se cambia.")
        tmp = rol or Rol(alcance=d["alcance"])
        tmp.alcance = d["alcance"]
        for e in roles.validar_permisos(request.user, tmp, elegidos):
            form.add_error(None, e)
        if form.errors:
            registrar(request, "roles", "editar" if rol else "crear", tipo=EA.SEGURIDAD, resultado=EA.DENEGADO,
                      objeto_repr=getattr(rol, "codigo", d.get("codigo") or ""), detalle={"errores": [str(x) for x in form.non_field_errors()]})
            return render(request, self.template, self._ctx(request, rol, form, elegidos))
        antes = rol.codenames() if rol else set()
        datos_antes = {"nombre": rol.nombre, "descripcion": rol.descripcion, "alcance": rol.alcance,
                       "activo": rol.activo} if rol else {}
        if rol is None:
            rol = roles.crear_rol(d["codigo"], d["nombre"], d["descripcion"], d["alcance"])
        else:
            Rol.objects.filter(pk=rol.pk).update(nombre=d["nombre"], descripcion=d["descripcion"],
                                                 alcance=d["alcance"], activo=d["activo"])
            rol.refresh_from_db()
        roles.fijar_permisos(rol, elegidos)
        cambios = diff(datos_antes, {"nombre": rol.nombre, "descripcion": rol.descripcion, "alcance": rol.alcance,
                                     "activo": rol.activo})
        agregados, quitados = sorted(elegidos - antes), sorted(antes - elegidos)
        if agregados:
            cambios.append({"campo": "permisos concedidos", "antes": "", "despues": ", ".join(agregados)})
        if quitados:
            cambios.append({"campo": "permisos retirados", "antes": ", ".join(quitados), "despues": ""})
        registrar(request, "roles", "editar" if datos_antes else "crear", tipo=EA.CAMBIO, objeto=rol,
                  objeto_repr=rol.codigo, cambios=cambios)
        messages.success(request, f"Rol «{rol.nombre}» guardado: {len(elegidos)} permisos.")
        return redirect("admin_rol", pk=rol.pk)


# ── Homologaciones ───────────────────────────────────────────────────────────

@method_decorator(login_required, name="dispatch")
class HomologacionesView(View):
    def get(self, request):
        from etl.models import Homologacion
        u = request.user
        qs = Homologacion.objects.select_related("municipio", "solicitado_por", "decidido_por", "proceso")
        ids = permisos.municipios_ids(u)
        if ids is not None:
            qs = qs.filter(municipio_id__in=ids)
        elif u.municipio_id:
            qs = qs.filter(municipio_id=u.municipio_id)
        estado = request.GET.get("estado", "abiertas")
        if estado == "abiertas":
            qs = qs.filter(estado__in=Homologacion.ABIERTAS)
        elif estado in dict(Homologacion.ESTADOS):
            qs = qs.filter(estado=estado)
        tipo = request.GET.get("tipo", "")
        if tipo in dict(Homologacion.TIPOS):
            qs = qs.filter(tipo=tipo)
        conteo = dict(Homologacion.objects.filter(**({"municipio_id__in": ids} if ids is not None else {}))
                      .values("estado").annotate(n=Count("id")).values_list("estado", "n"))
        from etl.services import cuadre_caldas as cc
        return render(request, "administracion/homologaciones.html", {
            "lista": qs[:200], "estado": estado, "tipo": tipo, "estados": Homologacion.ESTADOS,
            "tipos": Homologacion.TIPOS, "conteo": conteo,
            "abiertas": sum(conteo.get(k, 0) for k in Homologacion.ABIERTAS), "procesos": cc.procesos_habilitados(u),
            "p": roles.permisos_de(u)})


@method_decorator(login_required, name="dispatch")
class HomologacionView(View):
    def _obj(self, request, pk):
        from etl.models import Homologacion
        h = get_object_or_404(Homologacion.objects.select_related("municipio", "proceso"), pk=pk)
        if not permisos.del_municipio(request.user, h.municipio):
            registrar(request, "homologaciones", "consulta_denegada", tipo=EA.SEGURIDAD, resultado=EA.DENEGADO,
                      objeto_repr=f"#{pk}")
            raise PermissionDenied("Homologación de otro municipio.")
        return h

    def get(self, request, pk):
        from etl.services import homologaciones as hs
        from etl.services import simulacion_caldas as sc
        from muni.models import CIIUMunicipio, ConceptoMunicipio
        h = self._obj(request, pk)
        p = sc.POR_ID.get(h.propuesta) or {}
        referencias = []
        if h.tipo == h.CIIU:
            referencias = list(CIIUMunicipio.objects.filter(codigo=h.objeto).exclude(municipio=h.municipio)
                               .select_related("municipio").order_by("municipio__nombre"))
        conceptos = ConceptoMunicipio.objects.filter(municipio=h.municipio).order_by("codigo") if h.tipo == h.RENGLON else []
        historial = EA.objects.filter(modulo="homologaciones", objeto_id=str(h.pk)).select_related("usuario").order_by("-fecha")
        u = request.user
        return render(request, "administracion/homologacion.html", {
            "h": h, "prop": p, "referencias": referencias, "conceptos": conceptos, "historial": historial,
            "afectados": hs.afectados(h) if h.estado in h.ABIERTAS else [],
            "tipos_ciiu": CIIUMunicipio.TIPO_CHOICES, "municipios": Municipio.objects.filter(activo=True).order_by("nombre"),
            "puede_aprobar": permisos.puede(u, "homologaciones", "aprobar", h.municipio),
            "puede_aplicar": permisos.puede(u, "homologaciones", "ejecutar", h.municipio),
        })

    def post(self, request, pk):
        from etl.services import homologaciones as hs
        h = self._obj(request, pk)
        accion = request.POST.get("accion", "")
        try:
            if accion == "aprobar":
                hs.aprobar(h, request.user, request.POST, request)
                messages.success(request, "Homologación aprobada. Aún no se aplica: revise y use «Aplicar».")
            elif accion == "rechazar":
                hs.rechazar(h, request.user, request.POST.get("observaciones", ""), request)
                messages.success(request, "Homologación rechazada.")
            elif accion == "aplicar":
                hs.aplicar(h, request.user, request)
                r = h.resultado or {}
                if r.get("ejecucion"):
                    messages.success(request, f"Aplicada. Reproceso #{r['ejecucion']}: {r.get('cuadrados_despues', 0)} de "
                                              f"{r.get('radicados', 0)} radicados quedaron cuadrados.")
                else:
                    messages.warning(request, "Aplicada en la parametrización. " + (r.get("reproceso") or
                                     "No había radicados afectados para reprocesar."))
            elif accion == "revertir":
                hs.revertir(h, request.user, request.POST.get("observaciones", ""), request)
                messages.success(request, "Regla revertida: los próximos procesamientos ya no la usan.")
            else:
                messages.error(request, "Acción no reconocida.")
        except hs.Rechazo as e:
            messages.error(request, str(e))
        return redirect("admin_homologacion", pk=h.pk)


# ── Comparación entre municipios ─────────────────────────────────────────────

@method_decorator(login_required, name="dispatch")
class CompararView(View):
    def get(self, request):
        from etl.services import comparacion
        disponibles = list(municipios_seleccionables(request.user))
        por_id = {str(m.pk): m for m in disponibles}
        a = por_id.get(request.GET.get("origen", ""))
        b = por_id.get(request.GET.get("destino", ""))
        res = comparacion.comparar(a, b) if a and b and a != b else None
        if res:
            registrar(request, "homologaciones", "comparar_municipios", tipo=EA.ACCESO,
                      detalle={"origen": a.codigo, "destino": b.codigo})
        return render(request, "administracion/comparar.html", {
            "municipios": disponibles, "a": a, "b": b, "res": res, "q": request.GET.get("q", "").strip(),
            "vista": request.GET.get("vista", "ciiu")})
