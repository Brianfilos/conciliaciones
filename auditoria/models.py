"""
Auditoría funcional de CuadraICA (quién hizo qué, cuándo, en qué municipio y con qué resultado).

- SesionUsuario: un ingreso exitoso y cómo terminó.
- EventoAuditoria: registro de solo inserción (no se puede editar ni borrar desde la app, el
  admin ni el ORM; solo el comando de retención `podar_auditoria` borra lo vencido).

No guarda contraseñas, tokens, cookies ni la llave de sesión. Los datos de contribuyentes se
referencian por radicado; correos y documentos se enmascaran (ver registro.enmascarar).
"""
import uuid

from django.conf import settings
from django.db import models


class SoloInsercionError(Exception):
    pass


class _SoloInsercionQS(models.QuerySet):
    def update(self, **kwargs):
        raise SoloInsercionError("Los eventos de auditoría no se modifican.")

    def delete(self):
        if getattr(self, "_retencion_autorizada", False):
            return super().delete()
        raise SoloInsercionError("Los eventos de auditoría no se borran (ver podar_auditoria).")

    def para_retencion(self):
        """QuerySet que sí puede borrarse: solo lo usa el comando de retención."""
        qs = self._chain()
        qs._retencion_autorizada = True
        return qs

    def _chain(self):
        c = super()._chain()
        c._retencion_autorizada = getattr(self, "_retencion_autorizada", False)
        return c


class SesionUsuario(models.Model):
    VOLUNTARIO, EXPIRADA, REVOCADA, NO_CONFIRMADO = "VOLUNTARIO", "EXPIRADA", "REVOCADA", "NO_CONFIRMADO"
    MOTIVOS = [
        (VOLUNTARIO, "Cierre voluntario"),
        (EXPIRADA, "Expirada por inactividad"),
        (REVOCADA, "Revocada (usuario desactivado o contraseña cambiada)"),
        (NO_CONFIRMADO, "Cierre no confirmado"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sesiones_auditoria")
    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    inicio = models.DateTimeField(db_index=True)
    # False cuando la sesión ya existía antes de activar la auditoría: no se conoce su inicio real
    inicio_confirmado = models.BooleanField(default=True)
    ultima_actividad = models.DateTimeField(db_index=True)
    cierre = models.DateTimeField(null=True, blank=True)   # solo cuando la hora se conoce
    motivo_cierre = models.CharField(max_length=15, choices=MOTIVOS, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    navegador = models.CharField(max_length=200, blank=True)
    dispositivo = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["-inicio"]
        verbose_name = "sesión de usuario"
        verbose_name_plural = "sesiones de usuario"
        indexes = [models.Index(fields=["usuario", "inicio"]), models.Index(fields=["municipio", "inicio"])]

    @property
    def abierta(self):
        return not self.motivo_cierre

    def __str__(self):
        return f"{self.usuario} · {self.inicio:%d/%m/%Y %H:%M}"


class EventoAuditoria(models.Model):
    ACCESO, OPERACION, CAMBIO, SEGURIDAD, ERROR = "ACCESO", "OPERACION", "CAMBIO", "SEGURIDAD", "ERROR"
    TIPOS = [(ACCESO, "Acceso"), (OPERACION, "Operación"), (CAMBIO, "Cambio"),
             (SEGURIDAD, "Seguridad"), (ERROR, "Error")]
    OK, FALLIDO, REVERTIDO, DENEGADO = "OK", "FALLIDO", "REVERTIDO", "DENEGADO"
    RESULTADOS = [(OK, "Confirmado"), (FALLIDO, "Fallido"), (REVERTIDO, "Revertido"), (DENEGADO, "Denegado")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # identificador de trazabilidad
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="eventos_auditoria")
    usuario_texto = models.CharField(max_length=150, blank=True)  # nombre tecleado en un ingreso fallido
    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    sesion = models.ForeignKey(SesionUsuario, on_delete=models.PROTECT, null=True, blank=True, related_name="eventos")
    tipo = models.CharField(max_length=10, choices=TIPOS)
    modulo = models.CharField(max_length=30)
    accion = models.CharField(max_length=40)
    objeto_tipo = models.CharField(max_length=60, blank=True)
    objeto_id = models.CharField(max_length=64, blank=True)
    objeto_repr = models.CharField(max_length=200, blank=True)
    resultado = models.CharField(max_length=10, choices=RESULTADOS, default=OK)
    detalle = models.JSONField(default=dict, blank=True)
    cambios = models.JSONField(default=list, blank=True)   # [{campo, antes, despues}]
    motivo = models.CharField(max_length=300, blank=True)
    origen = models.CharField(max_length=10, default="APP")  # APP | ADMIN | SISTEMA | COMANDO
    ejecucion = models.ForeignKey("etl.Ejecucion", on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name="eventos_auditoria")
    ejecucion_uuid = models.UUIDField(null=True, blank=True, db_index=True)  # sobrevive a «Limpiar proceso»
    ip = models.GenericIPAddressField(null=True, blank=True)
    traza_request = models.UUIDField(null=True, blank=True)

    objects = _SoloInsercionQS.as_manager()

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "evento de auditoría"
        verbose_name_plural = "eventos de auditoría"
        indexes = [
            models.Index(fields=["municipio", "fecha"]),
            models.Index(fields=["usuario", "fecha"]),
            models.Index(fields=["tipo", "fecha"]),
            models.Index(fields=["modulo", "accion"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise SoloInsercionError("Los eventos de auditoría no se modifican.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise SoloInsercionError("Los eventos de auditoría no se borran (ver podar_auditoria).")

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y %H:%M} · {self.modulo}.{self.accion} · {self.resultado}"
