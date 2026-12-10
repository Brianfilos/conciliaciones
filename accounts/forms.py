from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password

from muni.models import Municipio

User = get_user_model()


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label='Usuario',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Nombre de usuario',
            'autofocus': True,
        })
    )
    password = forms.CharField(
        label='Contraseña',
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Contraseña',
        })
    )


class RecuperarForm(forms.Form):
    email = forms.EmailField(widget=forms.EmailInput(attrs={
        'class': 'form-control', 'placeholder': 'Correo electrónico', 'autofocus': True}))


class CambiarPasswordForm(forms.Form):
    """Cambio de contraseña. Si viene de una contraseña temporal no pide la actual."""
    actual = forms.CharField(label='Contraseña actual', required=False, widget=forms.PasswordInput(
        attrs={'class': 'form-control', 'autocomplete': 'current-password'}))
    nueva1 = forms.CharField(label='Contraseña nueva', widget=forms.PasswordInput(
        attrs={'class': 'form-control', 'autocomplete': 'new-password'}))
    nueva2 = forms.CharField(label='Repite la contraseña nueva', widget=forms.PasswordInput(
        attrs={'class': 'form-control', 'autocomplete': 'new-password'}))

    def __init__(self, usuario, forzado, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario, self.forzado = usuario, forzado
        if forzado:
            del self.fields['actual']

    def clean(self):
        d = super().clean()
        if not self.forzado and not self.usuario.check_password(d.get('actual', '')):
            self.add_error('actual', 'La contraseña actual no es correcta.')
        n1, n2 = d.get('nueva1'), d.get('nueva2')
        if n1 and n2:
            if n1 != n2:
                self.add_error('nueva2', 'Las contraseñas no coinciden.')
            else:
                try:
                    validate_password(n1, self.usuario)
                except forms.ValidationError as e:
                    self.add_error('nueva1', e)
        return d


class UsuarioForm(forms.ModelForm):
    """Alta y edición de usuarios. Solo ofrece los roles y municipios que el actor puede
    conceder (antiescalamiento) y protege la última cuenta activa de Superadministrador."""
    MODO = [('temporal', 'Generar una contraseña temporal y enviarla por correo (recomendado)'),
            ('manual', 'Definir la contraseña yo mismo')]

    modo_clave = forms.ChoiceField(label='Contraseña inicial', choices=MODO, initial='temporal',
                                   widget=forms.RadioSelect, required=False)
    password = forms.CharField(label='Contraseña', required=False, widget=forms.PasswordInput(
        attrs={'class': 'form-control', 'autocomplete': 'new-password'}))
    forzar_cambio = forms.BooleanField(label='Pedir que la cambie en su primer ingreso', required=False, initial=True)
    rol = forms.ChoiceField(label='Rol', widget=forms.RadioSelect)

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'municipio', 'municipios_adicionales', 'rol', 'is_active']
        labels = {'username': 'Usuario', 'first_name': 'Nombres', 'last_name': 'Apellidos',
                  'email': 'Correo electrónico', 'municipio': 'Municipio principal',
                  'municipios_adicionales': 'Municipios adicionales autorizados',
                  'is_active': 'Puede ingresar (activo)'}
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'municipio': forms.Select(attrs={'class': 'form-select'}),
            'municipios_adicionales': forms.CheckboxSelectMultiple,
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, actor=None, **kwargs):
        from . import permisos, roles
        super().__init__(*args, **kwargs)
        self.actor = actor
        self.creando = self.instance.pk is None
        municipios = Municipio.objects.filter(activo=True).order_by('orden', 'nombre')
        ids = permisos.municipios_ids(actor) if actor is not None else None
        if ids is not None:
            municipios = municipios.filter(id__in=ids)
        self.fields['municipio'].queryset = municipios
        self.fields['municipio'].required = False
        self.fields['municipio'].empty_label = 'Sin municipio (solo roles globales)'
        self.fields['municipios_adicionales'].queryset = municipios
        self.fields['municipios_adicionales'].required = False
        self.fields['first_name'].required = False
        self.fields['last_name'].required = False
        self.asignables = {r.codigo: r for r in roles.roles_asignables(actor)} if actor is not None else {}
        opciones = [(c, r.nombre) for c, r in self.asignables.items()]
        actual = self.instance.rol if not self.creando else None
        if actual and actual not in self.asignables:
            # Rol que el actor no puede conceder: se muestra pero no se puede cambiar ni quitar.
            opciones.insert(0, (actual, self.instance.get_rol_display()))
            self.fields['rol'].disabled = True
        self.fields['rol'].choices = opciones
        if actual:
            self.fields['rol'].initial = actual
        if not self.creando:
            for k in ('modo_clave', 'password', 'forzar_cambio'):
                del self.fields[k]

    def clean_email(self):
        e = self.cleaned_data['email'].strip()
        if User.objects.filter(email__iexact=e).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe un usuario con ese correo.')
        return e

    def clean_is_active(self):
        activo = self.cleaned_data['is_active']
        if not activo and self.actor is not None and self.instance.pk == self.actor.pk:
            raise forms.ValidationError('No puedes desactivar tu propio usuario.')
        return activo

    def clean(self):
        from . import roles
        from .models import Rol
        d = super().clean()
        if self.creando and d.get('modo_clave') == 'manual':
            try:
                validate_password(d.get('password') or '', User(username=d.get('username', ''), email=d.get('email', '')))
            except forms.ValidationError as e:
                self.add_error('password', e)
        codigo = d.get('rol')
        rol = Rol.objects.filter(codigo=codigo).first()
        if rol is None:
            self.add_error('rol', 'Seleccione un rol válido.')
            return d
        if not self.fields['rol'].disabled and codigo not in self.asignables:
            self.add_error('rol', 'No puede asignar un rol con permisos que usted no tiene.')
        if rol.alcance == Rol.MUNICIPAL and not d.get('municipio'):
            self.add_error('municipio', 'Este rol trabaja por municipio: seleccione el municipio principal.')
        if not self.creando:
            original = User.objects.get(pk=self.instance.pk)
            if roles.es_ultimo_superadmin(original) and (codigo != 'SUPERADMIN' or not d.get('is_active', True)):
                self.add_error(None, 'Es la última cuenta activa de Superadministrador GOBS: no se puede '
                                     'desactivar ni cambiar de rol (se perdería el acceso administrativo).')
        return d
