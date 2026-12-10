from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.views import View

from muni.models import Municipio
from . import correo, seguridad
from .forms import CambiarPasswordForm, LoginForm, RecuperarForm, UsuarioForm

User = get_user_model()


class LoginView(View):
    def get(self, request):
        if request.user.is_authenticated:
            return redirect('municipio_home')
        form = LoginForm(request)
        return render(request, 'login.html', {'form': form})

    def post(self, request):
        nombre = request.POST.get('username', '').strip()
        if seguridad.bloqueado(request, nombre):
            # Ni se revisa la contraseña: así la fuerza bruta no obtiene ninguna pista
            aviso = (f'Demasiados intentos fallidos. Espera {settings.LOGIN_VENTANA_MIN} minutos '
                     'e inténtalo de nuevo, o usa «¿Olvidó su contraseña?».')
            return render(request, 'login.html', {'form': LoginForm(request), 'bloqueo': aviso}, status=429)
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            usuario = form.get_user()
            seguridad.limpiar(usuario.username)
            if getattr(usuario, '_con_temporal', False):
                # Entró con la contraseña temporal: debe elegir una nueva antes de seguir
                usuario.debe_cambiar_password = True
                usuario.save(update_fields=['debe_cambiar_password'])
            elif usuario.password_temporal:
                # Entró con su contraseña de siempre: la temporal ya no hace falta
                correo.limpiar_temporal(usuario)
                usuario.save(update_fields=['password_temporal', 'password_temporal_expira'])
            login(request, usuario)
            if usuario.municipio_id:
                from etl.services import auto_refresh
                auto_refresh.disparar_para_municipio(usuario.municipio.codigo)
            return redirect('municipio_home')
        seguridad.registrar_fallo(request, nombre)
        return render(request, 'login.html', {'form': form})


class LogoutView(View):
    def post(self, request):
        logout(request)
        return redirect('login')

    def get(self, request):
        # S6: cerrar sesión solo por POST con CSRF. Un GET (enlace o imagen de un tercero) no cierra la sesión.
        if request.user.is_authenticated:
            return redirect('municipio_home')
        return redirect('login')


@method_decorator(login_required, name='dispatch')
class HomeView(View):
    def get(self, request):
        return redirect('municipio_home')


@method_decorator(login_required, name='dispatch')
class PerfilView(View):
    def get(self, request):
        return render(request, 'accounts/perfil.html', {'user': request.user})


# ── Recuperación de contraseña ───────────────────────────────────────────────

class RecuperarPasswordView(View):
    """Envía una contraseña temporal al correo. La respuesta es siempre la misma (no revela
    qué correos existen) y se limita a un envío cada pocos minutos por usuario."""

    def get(self, request):
        return render(request, 'password_reset.html', {'form': RecuperarForm(), 'enviado': False})

    def post(self, request):
        form = RecuperarForm(request.POST)
        if form.is_valid():
            usuario = User.objects.filter(email__iexact=form.cleaned_data['email'], is_active=True).first()
            if usuario and not correo.temporal_reciente(usuario):
                plano = correo.asignar_temporal(usuario)
                correo.enviar_temporal(usuario, plano)
            return render(request, 'password_reset.html', {'form': RecuperarForm(), 'enviado': True,
                                                           'espera': settings.PASSWORD_TEMPORAL_ESPERA_MIN})
        return render(request, 'password_reset.html', {'form': form, 'enviado': False})


@method_decorator(login_required, name='dispatch')
class CambiarPasswordView(View):
    def _forzado(self, request):
        return request.user.debe_cambiar_password

    def get(self, request):
        forzado = self._forzado(request)
        return render(request, 'accounts/cambiar_password.html',
                      {'form': CambiarPasswordForm(request.user, forzado), 'forzado': forzado})

    def post(self, request):
        forzado = self._forzado(request)
        form = CambiarPasswordForm(request.user, forzado, request.POST)
        if not form.is_valid():
            return render(request, 'accounts/cambiar_password.html', {'form': form, 'forzado': forzado})
        u = request.user
        u.set_password(form.cleaned_data['nueva1'])
        u.debe_cambiar_password = False
        correo.limpiar_temporal(u)
        u.save()
        update_session_auth_hash(request, u)
        _auditar_usuario(request, 'cambio_password_propio', u, motivo='forzado' if forzado else '')
        messages.success(request, 'Tu contraseña se cambió correctamente.')
        return redirect('municipio_home')


# ── Administración de usuarios (solo superusuario) ───────────────────────────

_CAMPOS_USUARIO = ('username', 'email', 'first_name', 'last_name', 'municipio_id', 'rol',
                   'is_active', 'is_staff', 'is_superuser', 'debe_cambiar_password')


def _foto(u):
    d = {c: getattr(u, c, None) for c in _CAMPOS_USUARIO}
    if u.pk:
        d['municipios_adicionales'] = ', '.join(sorted(u.municipios_adicionales.values_list('codigo', flat=True)))
    return d


def puede_gestionar(actor, objetivo):
    """El actor administra a ese usuario: el Superadministrador a todos; otro actor solo a
    usuarios de sus municipios cuyo rol él mismo podría asignar (sin escalar privilegios)."""
    from . import permisos, roles
    if permisos.es_superadmin(actor):
        return True
    if objetivo.is_superuser or permisos.es_superadmin(objetivo):
        return False
    ids = permisos.municipios_ids(actor) or set()
    suyos = ({objetivo.municipio_id} if objetivo.municipio_id else set()) | set(
        objetivo.municipios_adicionales.values_list('id', flat=True))
    rol = roles.grupo_de(objetivo.rol)
    return bool(suyos) and suyos <= ids and rol is not None and roles.puede_asignar_rol(actor, rol)


def _usuarios_visibles(actor):
    from . import permisos
    qs = User.objects.select_related('municipio')
    ids = permisos.municipios_ids(actor)
    if ids is None:
        return qs
    return qs.filter(Q(municipio_id__in=ids) | Q(municipios_adicionales__id__in=ids)).exclude(
        Q(is_superuser=True) | Q(rol='SUPERADMIN')).distinct()


def _auditar_usuario(request, accion, u, cambios=None, motivo=''):
    """Evento de auditoría de la gestión de usuarios (nunca guarda contraseñas)."""
    from auditoria.models import EventoAuditoria as EA
    from auditoria.registro import registrar
    registrar(request, 'usuarios', accion, tipo=EA.CAMBIO if accion != 'cambio_password_propio' else EA.SEGURIDAD,
              objeto=u, objeto_repr=u.username, municipio=u.municipio, cambios=cambios, motivo=motivo)


class SuperusuarioMixin:
    """Gestión de usuarios: exige el permiso del catálogo (usuarios__*). El Superadministrador
    GOBS gestiona todos; un rol municipal con ese permiso solo los de sus municipios."""
    accion_requerida = 'consultar'

    @method_decorator(login_required)
    def dispatch(self, request, *args, **kwargs):
        from . import permisos
        accion = 'consultar' if request.method == 'GET' else self.accion_requerida
        if not permisos.puede(request.user, 'usuarios', accion):
            raise PermissionDenied('Su rol no permite administrar usuarios.')
        if 'pk' in kwargs:
            objetivo = get_object_or_404(User, pk=kwargs['pk'])
            if not puede_gestionar(request.user, objetivo):
                from auditoria.models import EventoAuditoria as EA
                from auditoria.registro import registrar
                registrar(request, 'usuarios', 'gestion_denegada', tipo=EA.SEGURIDAD, resultado=EA.DENEGADO,
                          objeto=objetivo, objeto_repr=objetivo.username)
                raise PermissionDenied('No puede administrar este usuario.')
        return super().dispatch(request, *args, **kwargs)


def _avisar_envio(request, usuario, plano, enviado, motivo):
    if enviado:
        messages.success(request, f'Se envió la contraseña temporal a {usuario.email}. '
                                  f'Vence en {settings.PASSWORD_TEMPORAL_HORAS} horas y pedirá el cambio al ingresar.')
    else:
        messages.warning(request, f'No se pudo enviar el correo a {usuario.email} (revisa la configuración de correo). '
                                  f'Entrégale esta contraseña temporal tú mismo, no se mostrará de nuevo: {plano}')


class UsuariosListaView(SuperusuarioMixin, View):
    def get(self, request):
        q = request.GET.get('q', '').strip()
        municipio = request.GET.get('municipio', '')
        rol = request.GET.get('rol', '')
        estado = request.GET.get('estado', '')
        acceso = request.GET.get('acceso', '')
        qs = _usuarios_visibles(request.user).order_by('municipio__orden', 'username')
        if q:
            qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q)
                           | Q(first_name__icontains=q) | Q(last_name__icontains=q))
        if municipio.isdigit():
            qs = qs.filter(Q(municipio_id=int(municipio)) | Q(municipios_adicionales__id=int(municipio))).distinct()
        from .models import Rol
        if rol and Rol.objects.filter(codigo=rol).exists():
            qs = qs.filter(rol=rol)
        from datetime import timedelta
        from django.utils import timezone
        if acceso == 'nunca':
            qs = qs.filter(last_login__isnull=True)
        elif acceso in ('7', '30', '90'):
            qs = qs.filter(last_login__gte=timezone.now() - timedelta(days=int(acceso)))
        elif acceso == 'mas90':
            qs = qs.filter(last_login__lt=timezone.now() - timedelta(days=90))
        if estado == 'activos':
            qs = qs.filter(is_active=True)
        elif estado == 'inactivos':
            qs = qs.filter(is_active=False)
        from django.db.models import Max
        from auditoria.models import SesionUsuario
        usuarios = list(qs.prefetch_related('municipios_adicionales'))
        actividad = dict(SesionUsuario.objects.filter(usuario__in=usuarios).values('usuario')
                         .annotate(m=Max('ultima_actividad')).values_list('usuario', 'm'))
        roles_nombre = dict(Rol.objects.values_list('codigo', 'nombre'))
        for u in usuarios:
            u.ultima_actividad = actividad.get(u.pk)
            u.rol_nombre = roles_nombre.get(u.rol, u.rol)
        from .middleware import municipios_seleccionables
        return render(request, 'accounts/usuarios_lista.html', {
            'usuarios': usuarios, 'total': _usuarios_visibles(request.user).count(),
            'municipios': municipios_seleccionables(request.user),
            'roles': list(Rol.objects.values_list('codigo', 'nombre')),
            'f': {'q': q, 'municipio': municipio, 'rol': rol, 'estado': estado, 'acceso': acceso},
        })


class UsuarioCrearView(SuperusuarioMixin, View):
    accion_requerida = 'crear'

    def get(self, request):
        return render(request, 'accounts/usuario_form.html',
                      {'form': UsuarioForm(actor=request.user, initial={'is_active': True}), 'creando': True})

    def post(self, request):
        form = UsuarioForm(request.POST, actor=request.user)
        if not form.is_valid():
            return render(request, 'accounts/usuario_form.html', {'form': form, 'creando': True})
        u = form.save(commit=False)
        d = form.cleaned_data
        if d['modo_clave'] == 'manual':
            u.set_password(d['password'])
            u.debe_cambiar_password = bool(d['forzar_cambio'])
            u.save()
            form.save_m2m()
            messages.success(request, f'Usuario {u.username} creado con la contraseña que definiste.')
        else:
            u.set_unusable_password()
            u.save()
            form.save_m2m()
            plano = correo.asignar_temporal(u)
            _avisar_envio(request, u, plano, correo.enviar_temporal(u, plano, motivo='alta'), 'alta')
        from auditoria.registro import diff
        _auditar_usuario(request, 'crear', u, cambios=diff({}, _foto(u)),
                         motivo='contraseña manual' if d['modo_clave'] == 'manual' else 'contraseña temporal')
        return redirect('usuarios')


def _ficha_usuario(u):
    """Último ingreso, última actividad, sesiones abiertas, intentos fallidos e historial."""
    from datetime import timedelta
    from django.utils import timezone
    from auditoria.models import EventoAuditoria as EA, SesionUsuario
    from .models import IntentoLogin
    sesiones = SesionUsuario.objects.filter(usuario=u)
    ult = sesiones.order_by('-ultima_actividad').values_list('ultima_actividad', flat=True).first()
    return {
        'ultima_actividad': ult,
        'sesiones_abiertas': list(sesiones.filter(motivo_cierre='').order_by('-ultima_actividad')[:10]),
        'intentos': list(IntentoLogin.objects.filter(usuario__iexact=u.username,
                                                     fecha__gte=timezone.now() - timedelta(days=30)).order_by('-fecha')[:20]),
        'historial': list(EA.objects.filter(Q(objeto_tipo__iendswith='customuser', objeto_id=str(u.pk))
                                            | Q(usuario_texto__iexact=u.username, resultado=EA.DENEGADO))
                          .select_related('usuario').order_by('-fecha')[:30]),
    }


class UsuarioEditarView(SuperusuarioMixin, View):
    accion_requerida = 'editar'

    def get(self, request, pk):
        u = get_object_or_404(User, pk=pk)
        return render(request, 'accounts/usuario_form.html',
                      {'form': UsuarioForm(instance=u, actor=request.user), 'creando': False, 'u': u,
                       **_ficha_usuario(u)})

    def post(self, request, pk):
        u = get_object_or_404(User, pk=pk)
        form = UsuarioForm(request.POST, instance=u, actor=request.user)
        if not form.is_valid():
            return render(request, 'accounts/usuario_form.html', {'form': form, 'creando': False, 'u': u,
                                                                  **_ficha_usuario(u)})
        antes = _foto(User.objects.get(pk=u.pk))
        form.save()
        from auditoria.registro import diff
        cambios = diff(antes, _foto(u))
        if cambios:
            _auditar_usuario(request, 'editar', u, cambios=cambios)
            if antes['is_active'] and not u.is_active:
                from auditoria.sesiones import revocar
                revocar(u, 'usuario desactivado', request)
        messages.success(request, f'Cambios guardados para {u.username}.')
        return redirect('usuarios')


class UsuarioAccionView(SuperusuarioMixin, View):
    """Acciones rápidas: contraseña temporal, contraseña manual, activar/desactivar, revocar sesiones."""
    accion_requerida = 'editar'

    def post(self, request, pk):
        from . import roles
        u = get_object_or_404(User, pk=pk)
        accion = request.POST.get('accion', '')
        volver = request.POST.get('volver', 'usuarios')
        if accion in ('activar', 'desactivar') and not roles.puede(request.user, 'usuarios', 'desactivar'):
            raise PermissionDenied('Su rol no permite activar ni desactivar usuarios.')
        if accion == 'revocar_sesiones':
            from auditoria.sesiones import revocar
            n = revocar(u, f'revocación manual por {request.user.username}', request)
            _auditar_usuario(request, 'revocar_sesiones', u, motivo=f'{n} sesión(es)')
            messages.success(request, f'Se cerraron {n} sesión(es) abiertas de {u.username}.' if n
                             else f'{u.username} no tenía sesiones abiertas registradas; se invalidaron las de Django.')
        elif accion == 'desactivar' and roles.es_ultimo_superadmin(u):
            messages.error(request, 'Es la última cuenta activa de Superadministrador GOBS: no se puede desactivar.')
        elif accion == 'temporal':
            plano = correo.asignar_temporal(u)
            _avisar_envio(request, u, plano, correo.enviar_temporal(u, plano), 'recuperacion')
            _auditar_usuario(request, 'password_temporal', u)
        elif accion == 'manual':
            nueva = request.POST.get('password', '')
            try:
                from django.contrib.auth.password_validation import validate_password
                validate_password(nueva, u)
            except Exception as e:  # noqa: BLE001 - ValidationError con la lista de motivos
                motivos = ' '.join(getattr(e, 'messages', [str(e)]))
                messages.error(request, f'La contraseña no es válida: {motivos}')
                return redirect('usuario_editar', pk=u.pk)
            u.set_password(nueva)
            u.debe_cambiar_password = request.POST.get('forzar_cambio') == 'on'
            correo.limpiar_temporal(u)
            u.save()
            _auditar_usuario(request, 'password_manual', u)
            from auditoria.sesiones import revocar
            revocar(u, 'contraseña cambiada por un administrador', request)
            messages.success(request, f'Se definió una nueva contraseña para {u.username}.')
        elif accion in ('activar', 'desactivar'):
            if u.pk == request.user.pk and accion == 'desactivar':
                messages.error(request, 'No puedes desactivar tu propio usuario.')
            else:
                antes = u.is_active
                u.is_active = accion == 'activar'
                u.save(update_fields=['is_active'])
                if antes != u.is_active:
                    _auditar_usuario(request, accion, u, cambios=[{'campo': 'is_active', 'antes': str(antes),
                                                                   'despues': str(u.is_active)}])
                    if not u.is_active:
                        from auditoria.sesiones import revocar
                        revocar(u, 'usuario desactivado', request)
                messages.success(request, f'Usuario {u.username} {"activado" if u.is_active else "desactivado"}.')
        else:
            messages.error(request, 'Acción no reconocida.')
        return redirect('usuario_editar', pk=u.pk) if volver == 'editar' else redirect('usuarios')
