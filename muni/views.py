import os
import mimetypes
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.utils.decorators import method_decorator
from django.views import View
from django.http import HttpResponse, Http404
from django.conf import settings
from django.contrib import messages
from accounts import permisos
import pandas as pd
from django.db import models as models
from .models import Municipio, CIIUMunicipio, ConceptoMunicipio


@method_decorator(login_required, name="dispatch")
class MunicipioHomeView(View):
    def get(self, request):
        municipio = request.user.municipio
        if not municipio:
            from accounts import permisos
            if permisos.es_superadmin(request.user):
                return redirect("admin_centro")      # "Todos los municipios": centro de administración
            return render(request, "home_sin_municipio.html")
        procesos = []
        if municipio.tiene_procesos:
            from etl.models import Proceso
            procesos = Proceso.objects.filter(municipio=municipio, activo=True)
        return render(request, "municipios/home.html", {"municipio": municipio, "procesos": procesos})


@method_decorator(login_required, name="dispatch")
class AdminMunicipioView(View):
    def _get_municipios(self, request):
        # Superusuario ve todos; admin normal ve solo el suyo
        if permisos.es_superadmin(request.user):
            return Municipio.objects.all() if request.user.municipio is None else Municipio.objects.filter(id=request.user.municipio.id)
        if request.user.municipio:
            return Municipio.objects.filter(id=request.user.municipio.id)
        return Municipio.objects.none()

    def get(self, request):
        if not request.user.is_admin:
            return redirect("municipio_home")
        from etl.models import Proceso
        municipios = self._get_municipios(request)
        # Agregar procesos a cada municipio para mostrar en la plantilla
        mun_list = []
        for mun in municipios:
            procesos = Proceso.objects.filter(municipio=mun, activo=True).order_by("orden", "nombre")
            mun_list.append({"mun": mun, "procesos": procesos})
        return render(request, "municipios/admin_municipio.html", {"mun_list": mun_list})


def _aud(request, modulo, accion, municipio, objeto=None, objeto_repr="", cambios=None, detalle=None,
         resultado="OK", archivo=None):
    """Trazabilidad de CIIU y conceptos (alta, edición, borrado, importación)."""
    from auditoria.models import EventoAuditoria as EA
    from auditoria.registro import registrar
    if archivo is not None:
        import hashlib
        archivo.seek(0)
        detalle = {**(detalle or {}), "archivo": archivo.name, "bytes": archivo.size,
                   "sha256": hashlib.sha256(archivo.read()).hexdigest()}
        archivo.seek(0)
    registrar(request, modulo, accion, tipo=EA.SEGURIDAD if resultado == "DENEGADO" else EA.CAMBIO,
              municipio=municipio, objeto=objeto, objeto_repr=objeto_repr, cambios=cambios,
              detalle=detalle, resultado=resultado)


def _foto(obj, campos):
    return {c: getattr(obj, c, None) for c in campos}


@method_decorator(login_required, name="dispatch")
class CargarCIIUView(View):
    def get(self, request, codigo):
        if not request.user.is_admin:
            return redirect("municipio_home")
        municipio = get_object_or_404(Municipio, codigo=codigo)
        if not permisos.es_admin_de(request.user, municipio):
            return redirect("municipio_home")
        q = request.GET.get("q", "").strip()
        qs = CIIUMunicipio.objects.filter(municipio=municipio).order_by("codigo")
        if q:
            qs = qs.filter(models.Q(codigo__icontains=q) | models.Q(descripcion__icontains=q))
        from django.core.paginator import Paginator
        paginator = Paginator(qs, 50)
        page = paginator.get_page(request.GET.get("page", 1))
        return render(request, "municipios/cargar_ciiu.html", {
            "municipio": municipio,
            "count": CIIUMunicipio.objects.filter(municipio=municipio).count(),
            "page_obj": page,
            "q": q,
        })

    def post(self, request, codigo):
        if not request.user.is_admin:
            return redirect("municipio_home")
        municipio = get_object_or_404(Municipio, codigo=codigo)
        if not permisos.es_admin_de(request.user, municipio):
            _aud(request, "parametros", "modificar_denegado", municipio, resultado="DENEGADO",
                 detalle={"ruta": request.path, "accion": request.POST.get("action", "importar")})
            return redirect("municipio_home")
        action = request.POST.get("action", "importar")

        if action == "eliminar":
            ciiu_id = request.POST.get("ciiu_id")
            for o in CIIUMunicipio.objects.filter(id=ciiu_id, municipio=municipio):
                _aud(request, "ciiu", "eliminar", municipio, o, o.codigo,
                     cambios=[{"campo": c, "antes": str(v), "despues": None}
                              for c, v in _foto(o, ("codigo", "descripcion", "tipo", "tarifa")).items()])
            CIIUMunicipio.objects.filter(id=ciiu_id, municipio=municipio).delete()
            messages.success(request, "Registro eliminado.")
            return redirect(f"{request.path}?q={request.POST.get('q','')}&page={request.POST.get('page',1)}")

        if action == "editar":
            ciiu_id = request.POST.get("ciiu_id")
            obj = get_object_or_404(CIIUMunicipio, id=ciiu_id, municipio=municipio)
            antes = _foto(obj, ("descripcion", "tipo", "tarifa"))
            obj.descripcion = request.POST.get("descripcion", obj.descripcion)[:300]
            obj.tipo = request.POST.get("tipo", obj.tipo).upper()[:15]
            try:
                obj.tarifa = float(request.POST.get("tarifa", obj.tarifa or 0))
            except (ValueError, TypeError):
                pass
            obj.save()
            from auditoria.registro import diff
            _aud(request, "ciiu", "editar", municipio, obj, obj.codigo,
                 cambios=diff(antes, _foto(obj, ("descripcion", "tipo", "tarifa"))))
            messages.success(request, f"CIIU {obj.codigo} actualizado.")
            return redirect(f"{request.path}?q={request.POST.get('q','')}&page={request.POST.get('page',1)}")

        # importar
        archivo = request.FILES.get("archivo")
        if not archivo:
            messages.error(request, "Selecciona un archivo.")
            return redirect("cargar_ciiu", codigo=codigo)
        try:
            df = pd.read_excel(archivo, dtype=str)
            df.columns = [c.strip() for c in df.columns]
            col_ciiu = next((c for c in df.columns if "CIIU" in c.upper()), None)
            col_desc = next((c for c in df.columns if "DESC" in c.upper()), None)
            col_tarifa = next((c for c in df.columns if "TARIFA" in c.upper()), None)
            col_tipo = next((c for c in df.columns if "TIPO" in c.upper()), None)
            created, updated = 0, 0
            for _, row in df.iterrows():
                codigo_ciiu = str(row.get(col_ciiu, "") or "").strip().zfill(4)
                if not codigo_ciiu or codigo_ciiu == "0000":
                    continue
                defaults = {"descripcion": str(row.get(col_desc, "") or "")[:300], "tipo": str(row.get(col_tipo, "") or "").upper()[:15]}
                if col_tarifa:
                    try:
                        defaults["tarifa"] = float(str(row.get(col_tarifa, 0) or 0).replace(",", "."))
                    except Exception:
                        pass
                obj, was_created = CIIUMunicipio.objects.update_or_create(municipio=municipio, codigo=codigo_ciiu, defaults=defaults)
                created += 1 if was_created else 0
                updated += 0 if was_created else 1
            messages.success(request, f"CIIU: {created} nuevos, {updated} actualizados.")
            _aud(request, "ciiu", "importar", municipio, archivo=archivo,
                 detalle={"nuevos": created, "actualizados": updated})
        except Exception as e:
            messages.error(request, f"Error: {e}")
            _aud(request, "ciiu", "importar", municipio, archivo=archivo, resultado="FALLIDO",
                 detalle={"error": type(e).__name__})
        return redirect("cargar_ciiu", codigo=codigo)


@method_decorator(login_required, name="dispatch")
class CargarConceptosView(View):
    def get(self, request, codigo):
        if not request.user.is_admin:
            return redirect("municipio_home")
        municipio = get_object_or_404(Municipio, codigo=codigo)
        if not permisos.es_admin_de(request.user, municipio):
            return redirect("municipio_home")
        q = request.GET.get("q", "").strip()
        qs = ConceptoMunicipio.objects.filter(municipio=municipio).order_by("codigo")
        if q:
            qs = qs.filter(models.Q(codigo__icontains=q) | models.Q(descripcion__icontains=q))
        from django.core.paginator import Paginator
        paginator = Paginator(qs, 50)
        page = paginator.get_page(request.GET.get("page", 1))
        return render(request, "municipios/cargar_conceptos.html", {
            "municipio": municipio,
            "count": ConceptoMunicipio.objects.filter(municipio=municipio).count(),
            "page_obj": page,
            "q": q,
        })

    def post(self, request, codigo):
        if not request.user.is_admin:
            return redirect("municipio_home")
        municipio = get_object_or_404(Municipio, codigo=codigo)
        if not permisos.es_admin_de(request.user, municipio):
            _aud(request, "parametros", "modificar_denegado", municipio, resultado="DENEGADO",
                 detalle={"ruta": request.path, "accion": request.POST.get("action", "importar")})
            return redirect("municipio_home")
        action = request.POST.get("action", "importar")

        if action == "eliminar":
            concepto_id = request.POST.get("concepto_id")
            for o in ConceptoMunicipio.objects.filter(id=concepto_id, municipio=municipio):
                _aud(request, "conceptos", "eliminar", municipio, o, o.codigo,
                     cambios=[{"campo": c, "antes": str(v), "despues": None}
                              for c, v in _foto(o, ("codigo", "descripcion", "tipo_proceso")).items()])
            ConceptoMunicipio.objects.filter(id=concepto_id, municipio=municipio).delete()
            messages.success(request, "Concepto eliminado.")
            return redirect(f"{request.path}?q={request.POST.get('q','')}&page={request.POST.get('page',1)}")

        if action == "editar":
            concepto_id = request.POST.get("concepto_id")
            obj = get_object_or_404(ConceptoMunicipio, id=concepto_id, municipio=municipio)
            antes = _foto(obj, ("descripcion", "tipo_proceso"))
            obj.descripcion = request.POST.get("descripcion", obj.descripcion)[:200]
            obj.tipo_proceso = request.POST.get("tipo_proceso", obj.tipo_proceso)[:30]
            obj.save()
            from auditoria.registro import diff
            _aud(request, "conceptos", "editar", municipio, obj, obj.codigo,
                 cambios=diff(antes, _foto(obj, ("descripcion", "tipo_proceso"))))
            messages.success(request, f"Concepto {obj.codigo} actualizado.")
            return redirect(f"{request.path}?q={request.POST.get('q','')}&page={request.POST.get('page',1)}")

        archivo = request.FILES.get("archivo")
        if not archivo:
            messages.error(request, "Selecciona un archivo.")
            return redirect("cargar_conceptos", codigo=codigo)
        try:
            df = pd.read_excel(archivo, dtype=str)
            df.columns = [c.strip() for c in df.columns]
            col_cod = next((c for c in df.columns if "COD" in c.upper()), df.columns[0])
            col_desc = next((c for c in df.columns if "DESC" in c.upper()), None)
            col_tipo = next((c for c in df.columns if "TIPO" in c.upper() or "PROCESO" in c.upper()), None)
            created, updated = 0, 0
            for _, row in df.iterrows():
                cod = str(row.get(col_cod, "") or "").strip()
                if not cod:
                    continue
                defaults = {"descripcion": str(row.get(col_desc, "") or "")[:200] if col_desc else ""}
                if col_tipo:
                    defaults["tipo_proceso"] = str(row.get(col_tipo, "") or "")[:30]
                obj, was_created = ConceptoMunicipio.objects.update_or_create(municipio=municipio, codigo=cod, defaults=defaults)
                created += 1 if was_created else 0
                updated += 0 if was_created else 1
            messages.success(request, f"Conceptos: {created} nuevos, {updated} actualizados.")
            _aud(request, "conceptos", "importar", municipio, archivo=archivo,
                 detalle={"nuevos": created, "actualizados": updated})
        except Exception as e:
            messages.error(request, f"Error: {e}")
        return redirect("cargar_conceptos", codigo=codigo)
