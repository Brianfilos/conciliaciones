from django.contrib.auth.models import AbstractUser, Group
from django.db import models

from . import catalogo

_SIN = object()


class CustomUser(AbstractUser):
    # Roles del sistema. Los roles personalizados viven en accounts.Rol (mismo `codigo`).
    ROL_CHOICES = [
        ('SUPERADMIN', 'Superadministrador GOBS'),
        ('ADMIN', 'Administrador'),
        ('OPERADOR', 'Operador'),
        ('ANALITICO', 'Analítico'),
        ('AUDITOR', 'Auditor'),
        ('CONSULTA', 'Usuario de consulta'),
    ]
    municipio = models.ForeignKey(
        'muni.Municipio',
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='usuarios'
    )
    # Municipios adicionales autorizados (usuarios que trabajan en varios municipios).
    municipios_adicionales = models.ManyToManyField('muni.Municipio', blank=True, related_name='usuarios_adicionales')
    # Código de accounts.Rol. Sin choices fijos: admite roles personalizados del catálogo.
    rol = models.CharField(max_length=20, default='OPERADOR')
    email = models.EmailField(unique=True, blank=False)

    # Contraseña temporal (recuperación por correo). Se guarda con hash, caduca y NO reemplaza
    # a la contraseña real: si el usuario no la usa, su contraseña de siempre sigue funcionando.
    password_temporal = models.CharField(max_length=128, blank=True, default='')
    password_temporal_expira = models.DateTimeField(null=True, blank=True)
    # Obliga a elegir una contraseña nueva en el próximo ingreso
    debe_cambiar_password = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.username} ({self.get_rol_display()})"

    def get_rol_display(self):
        nombre = Rol.objects.filter(codigo=self.rol).values_list('nombre', flat=True).first()
        return nombre or dict(self.ROL_CHOICES).get(self.rol, self.rol)

    def save(self, *args, **kwargs):
        """El selector de municipio cambia `municipio` solo en memoria (MunicipioActivoMiddleware).
        Al guardar se persiste siempre el municipio real del usuario."""
        real = getattr(self, '_municipio_real_id', _SIN)
        if real is _SIN or real == self.municipio_id:
            return super().save(*args, **kwargs)
        activo = self.municipio
        self.municipio_id = real
        try:
            return super().save(*args, **kwargs)
        finally:
            self.municipio = activo

    @property
    def is_superadmin(self):
        """Superadministrador funcional GOBS (no es el superusuario técnico de Django)."""
        return self.is_active and (self.rol == 'SUPERADMIN' or self.is_superuser)

    @property
    def is_admin(self):
        return self.rol in ('ADMIN', 'SUPERADMIN') or self.is_superuser

    @property
    def is_operador(self):
        return self.rol == 'OPERADOR'

    @property
    def is_analitico(self):
        return self.rol == 'ANALITICO'

    def nombre_completo(self):
        return self.get_full_name() or self.username


class IntentoLogin(models.Model):
    """Ingresos fallidos; sirven para bloquear temporalmente la fuerza bruta."""
    usuario = models.CharField(max_length=150, db_index=True)
    ip = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)


class Acceso(models.Model):
    """Sin tabla: solo ancla los permisos del catálogo (accounts.catalogo) en el sistema de
    permisos de Django."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = catalogo.todos()


class Rol(models.Model):
    """Rol de CuadraICA = Group de Django con permisos del catálogo."""
    GLOBAL, MUNICIPAL = 'GLOBAL', 'MUNICIPAL'
    ALCANCES = [(GLOBAL, 'Todos los municipios'), (MUNICIPAL, 'Municipios asignados')]

    codigo = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=80, unique=True)
    descripcion = models.CharField(max_length=300, blank=True)
    alcance = models.CharField(max_length=10, choices=ALCANCES, default=MUNICIPAL)
    sistema = models.BooleanField(default=False)     # rol del sistema: no se elimina
    protegido = models.BooleanField(default=False)   # no se modifican sus permisos (Superadministrador)
    activo = models.BooleanField(default=True)
    grupo = models.OneToOneField(Group, on_delete=models.PROTECT, related_name='rol_cuadra')
    creado = models.DateTimeField(auto_now_add=True)
    modificado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-sistema', 'nombre']
        verbose_name = 'rol'
        verbose_name_plural = 'roles'

    def __str__(self):
        return self.nombre

    def codenames(self):
        return set(self.grupo.permissions.values_list('codename', flat=True))
